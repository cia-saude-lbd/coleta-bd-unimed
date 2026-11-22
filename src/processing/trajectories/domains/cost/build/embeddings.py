"""Embeddings dos procedimentos (teste, sugestão do orientador): cada código de procedimento vira um vetor
a partir da sua descrição; os vetores são agrupados e projetados em 2D para o gráfico do app (cor =
categoria ou grupo, tamanho = custo). Lê os procedimentos já gravados do custo (não lê as views) e grava
um mapa por combinação de modelo e agrupamento em embeddings/<modelo>_<agrupamento>/ (procedimentos.parquet
e manifesto.json); o app só lê e deixa escolher o mapa.

- **Só os pacientes com câncer**: os códigos, o preço, o custo, os itens e os pacientes vêm só dos itens
  dos pacientes com um dos cânceres (`cancer_types`). Os grupos usam os códigos dos 3 juntos (a descrição
  de um código é a mesma em qualquer câncer); por_cancer.parquet guarda os itens, os pacientes e o custo
  de cada código em cada câncer, para o app filtrar o mapa pelo câncer.
- **Modelos de embedding** (`EMBEDDING_MODELS`, ou qualquer nome do sentence-transformers) e o `tfidf`
  (pedaços de 3 a 5 letras, sem modelo). Todos multilíngues (entendem português), nenhum médico.
- **Agrupamento** (`CLUSTERINGS`):
  - `kmeans`: o número de grupos é dado (`n_clusters`); todo código cai num grupo; o nome do grupo é a
    descrição do código mais perto do centro; mapa 2D por t-SNE;
  - `bertopic`: UMAP (5 dimensões) + HDBSCAN acham os grupos sozinhos (o número sai dos dados; quem não
    se encaixa fica no grupo 0, "sem tópico"); o nome são as palavras típicas do grupo (c-TF-IDF); mapa
    2D por UMAP. `min_topic_size` é o menor grupo; `n_topics` (opcional) junta os grupos até esse número.
- O texto é só a descrição (`procedimento`): o tipo, o rótulo e a categoria ficam de fora, para que os
  grupos venham do texto e possam ser comparados com as categorias.
- Destoa: o preço do código bem acima do preço dos outros códigos do mesmo grupo (z robusto do log do
  preço > OUTLIER_Z). São as "bolotas grandes" no meio de bolotas pequenas. O grupo 0 (sem tópico) não
  marca ninguém.
- Códigos sem descrição (ex.: -4, -6) ficam de fora: não há texto para o vetor.

Precisa do grupo opcional do Poetry: `poetry install --with embeddings`."""
import json
import re
from datetime import datetime

import numpy as np
import pandas as pd

from trajectories.config.storage import (NO_TOPIC_CLUSTER, PROCEDURE_BY_CANCER_COLUMNS,
                                         PROCEDURE_EMBEDDING_COLUMNS)
from trajectories.core.log import log
from trajectories.domains.cost.build.series import ALL_CANCERS

# nome curto -> (modelo do sentence-transformers, prefixo do texto, tamanho para baixar na 1ª vez)
EMBEDDING_MODELS = {
    "minilm": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "", "~470 MB"),
    "mpnet": ("sentence-transformers/paraphrase-multilingual-mpnet-base-v2", "", "~1,1 GB"),
    "e5": ("intfloat/multilingual-e5-base", "query: ", "~1,1 GB"),     # o e5 pede o prefixo "query: "
    "bge-m3": ("BAAI/bge-m3", "", "~2,3 GB; o mais lento em CPU"),
}
TFIDF = "tfidf"
DEFAULT_MODEL = "minilm"
CLUSTERINGS = ("kmeans", "bertopic")
DEFAULT_CLUSTERING = "bertopic"
DEFAULT_CLUSTERINGS = ("kmeans", "bertopic")   # o padrão grava os dois mapas (mesmos vetores)
DEFAULT_CLUSTERS = 30            # kmeans
DEFAULT_MIN_TOPIC_SIZE = 30      # bertopic: o menor grupo
# bertopic: palavras que não dão nome a grupo (só contam palavras de 3 letras ou mais, sem números)
TOPIC_STOPWORDS = ["das", "dos", "com", "sem", "para", "por", "nas", "nos", "uma", "aos", "pela", "pelo",
                   "que", "mcg", "und", "unid", "pct", "inc", "tipo", "cada"]
OUTLIER_Z = 3.0
MIN_PRICED_IN_CLUSTER = 5        # com menos códigos com preço no grupo, não dá para dizer quem destoa
MAD_FLOOR = 0.1                  # piso do desvio (log10): grupo de preços iguais não marca qualquer diferença
SEED = 42
READ_COLUMNS = ["id_pessoa", "cod_prod_med", "procedimento", "tipo", "rotulo", "categoria", "custo"]
TEXT_COLUMNS = ["procedimento", "tipo", "rotulo", "categoria"]


def model_key(model):
    """O nome curto do modelo (o da pasta do mapa): o de EMBEDDING_MODELS, tfidf ou o fim do nome."""
    if model in EMBEDDING_MODELS or model == TFIDF:
        return model
    return re.sub(r"[^a-z0-9-]+", "-", model.split("/")[-1].lower()).strip("-")


def run_name(model, clustering):
    """A pasta do mapa em embeddings/: <modelo>_<agrupamento>."""
    return f"{model_key(model)}_{clustering}"


def _weighted_median(values, weights):
    order = np.argsort(values)
    v, w = np.asarray(values)[order], np.asarray(weights)[order]
    return float(v[np.searchsorted(np.cumsum(w), w.sum() / 2)])


class ProcedureCatalog:
    """1 linha por código de procedimento usado nos pacientes com câncer, somando os buckets de
    procedimentos/. Cada paciente está num bucket só, então os pacientes de cada bucket se somam.
    `cancer_groups` = {câncer: ids}, com ALL_CANCERS (os 3 juntos); depois do build, `by_cancer` tem os
    números de cada código em cada câncer (PROCEDURE_BY_CANCER_COLUMNS)."""

    def __init__(self, layout, n_buckets, cancer_groups):
        self.layout = layout
        self.n_buckets = int(n_buckets)
        self.cancer_groups = {c: set(ids) for c, ids in cancer_groups.items()}
        self.cancer_patients = set().union(*self.cancer_groups.values())
        self.by_cancer = None

    @staticmethod
    def _numbers(d):
        g = d.groupby("cod_prod_med")
        return pd.DataFrame({"n_itens": g.size(), "n_itens_com_valor": g["custo"].count(),
                             "custo_total": g["custo"].sum(), "n_pacientes": g["id_pessoa"].nunique()})

    def build(self):
        sums, texts, prices, cancers = [], [], [], []
        step = max(1, self.n_buckets // 10)
        for b in range(self.n_buckets):
            if b % step == 0:
                log(f"embeddings: lendo procedimentos, bucket {b + 1}/{self.n_buckets}")
            f = self.layout.items_bucket(b)
            if not f.exists():
                continue
            d = pd.read_parquet(f, columns=READ_COLUMNS)
            d = d[d["procedimento"].notna() & d["cod_prod_med"].notna()
                  & d["id_pessoa"].isin(self.cancer_patients).to_numpy()]      # só os pacientes com câncer
            if d.empty:
                continue
            d = d.assign(cod_prod_med=d["cod_prod_med"].astype(str))
            sums.append(self._numbers(d))
            for cancer, ids in self.cancer_groups.items():
                part = d[d["id_pessoa"].isin(ids).to_numpy()]
                if len(part):
                    cancers.append(self._numbers(part).reset_index().assign(cancer=cancer))
            for col in TEXT_COLUMNS:
                texts.append(d.groupby(["cod_prod_med", col]).size().rename("n").reset_index()
                             .rename(columns={col: "valor"}).assign(coluna=col))
            prices.append(d.dropna(subset=["custo"]).groupby(["cod_prod_med", "custo"]).size().rename("n").reset_index())
        if not sums:
            raise RuntimeError(f"No procedures of cancer patients in {self.layout.items_dir}: "
                               "run `cost process` first.")
        log("embeddings: juntando os buckets (1 linha por código)")
        out = pd.concat(sums).groupby(level=0).sum()
        # a descrição, o tipo, o rótulo e a categoria mais frequentes de cada código
        t = pd.concat(texts).groupby(["coluna", "cod_prod_med", "valor"])["n"].sum().reset_index()
        t = t.sort_values(["coluna", "cod_prod_med", "n", "valor"], ascending=[True, True, False, True])
        top = t.drop_duplicates(["coluna", "cod_prod_med"]).pivot(index="cod_prod_med", columns="coluna", values="valor")
        out = out.join(top.reindex(columns=TEXT_COLUMNS))
        # preço unitário: a mediana do custo dos itens com valor (é uma tabela fixa por código)
        p = pd.concat(prices).groupby(["cod_prod_med", "custo"])["n"].sum().reset_index() if prices else None
        if p is not None and len(p):
            out["preco_unitario"] = p.groupby("cod_prod_med").apply(
                lambda g: _weighted_median(g["custo"], g["n"]), include_groups=False)
        else:
            out["preco_unitario"] = np.nan
        out["n_pacientes"] = out["n_pacientes"].astype(int)
        by = pd.concat(cancers, ignore_index=True)
        self.by_cancer = (by.groupby(["cod_prod_med", "cancer"], sort=False)
                          [["n_itens", "n_itens_com_valor", "n_pacientes", "custo_total"]].sum().reset_index()
                          [PROCEDURE_BY_CANCER_COLUMNS])
        return out.rename_axis("cod_prod_med").reset_index()


class ProcedureVectors:
    """Descrição -> vetor de norma 1 (a distância euclidiana fica equivalente à do cosseno)."""

    def __init__(self, model=DEFAULT_MODEL, seed=SEED):
        self.model, self.seed = model, seed

    @staticmethod
    def texts(catalog):
        return catalog["procedimento"].astype(str).str.lower().str.split().str.join(" ").tolist()

    def vectors(self, texts):
        from sklearn.preprocessing import normalize
        if self.model == TFIDF:
            from sklearn.decomposition import TruncatedSVD
            from sklearn.feature_extraction.text import TfidfVectorizer
            X = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                                strip_accents="unicode").fit_transform(texts)
            k = max(2, min(100, X.shape[1] - 1, X.shape[0] - 1))
            return normalize(TruncatedSVD(k, random_state=self.seed).fit_transform(X))
        name, prefix, size = EMBEDDING_MODELS.get(self.model, (self.model, "", "?"))
        log(f"embeddings: carregando o modelo {name} (na 1ª vez baixa {size})")
        from sentence_transformers import SentenceTransformer
        encoder = SentenceTransformer(name)
        log(f"embeddings: calculando os vetores de {len(texts)} descrições")
        X = encoder.encode([prefix + t for t in texts], batch_size=128, normalize_embeddings=True,
                           show_progress_bar=True)
        return np.asarray(X, dtype=float)

    @staticmethod
    def full_name(model):
        if model == TFIDF:
            return "tf-idf (3 a 5 caracteres) + SVD"
        return EMBEDDING_MODELS.get(model, (model,))[0]


class ProcedureEmbeddingBuilder:
    """Vetores -> grupos (KMeans ou BERTopic) e posição 2D, e quem destoa no preço do grupo."""

    def __init__(self, clustering=DEFAULT_CLUSTERING, n_clusters=DEFAULT_CLUSTERS,
                 min_topic_size=DEFAULT_MIN_TOPIC_SIZE, n_topics=None, seed=SEED):
        if clustering not in CLUSTERINGS:
            raise ValueError(f"clustering must be one of {CLUSTERINGS}")
        self.clustering, self.n_clusters, self.seed = clustering, int(n_clusters), seed
        self.min_topic_size, self.n_topics = int(min_topic_size), n_topics

    # ---------------------------------------------------------------- kmeans
    def project(self, X):
        """Posição 2D do kmeans: t-SNE (depois de reduzir a 50 dimensões com PCA, o usual). Com muito
        poucos códigos, só o PCA."""
        from sklearn.decomposition import PCA
        from sklearn.manifold import TSNE
        n = len(X)
        if n < 10:
            return PCA(2, random_state=self.seed).fit_transform(X) if n > 2 else np.zeros((n, 2))
        if X.shape[1] > 50:
            X = PCA(50, random_state=self.seed).fit_transform(X)
        perplexity = float(min(30, (n - 1) / 3))
        return TSNE(2, init="pca", perplexity=perplexity, random_state=self.seed).fit_transform(X)

    def clusters(self, X):
        """KMeans nos vetores. Os grupos são numerados do maior (1) para o menor."""
        from sklearn.cluster import KMeans
        k = max(1, min(self.n_clusters, len(X)))
        km = KMeans(k, n_init=10, random_state=self.seed).fit(X)
        dist = np.linalg.norm(X - km.cluster_centers_[km.labels_], axis=1)
        sizes = pd.Series(km.labels_).value_counts()
        rank = {c: i + 1 for i, c in enumerate(sizes.index)}
        return np.array([rank[c] for c in km.labels_]), dist

    def _kmeans(self, out, X):
        log(f"embeddings: agrupando em {self.n_clusters} grupos (KMeans)")
        out["cluster"], out["distancia_centro"] = self.clusters(X)
        log("embeddings: grupos ok; projetando em 2D (t-SNE)")
        xy = self.project(X)
        # o nome do grupo: a descrição do código mais perto do centro
        rep = out.loc[out.groupby("cluster")["distancia_centro"].idxmin(), ["cluster", "procedimento"]]
        names = {c: f"{c}: {str(p)[:45]}" for c, p in zip(rep["cluster"], rep["procedimento"])}
        return xy, out["cluster"].map(names)

    # ---------------------------------------------------------------- bertopic
    def topics(self, X, texts):
        """BERTopic com os vetores já calculados: UMAP (5 dimensões) + HDBSCAN acham os grupos (o número sai
        dos dados; quem não se encaixa fica no grupo 0) e o c-TF-IDF dá as palavras típicas de cada um.
        Devolve (grupo de cada código: 1 = o maior, 0 = sem tópico; {grupo: palavras})."""
        from bertopic import BERTopic
        from hdbscan import HDBSCAN
        from sklearn.feature_extraction.text import CountVectorizer
        from umap import UMAP
        n = len(X)
        model = BERTopic(
            umap_model=UMAP(n_neighbors=min(15, n - 1), n_components=min(5, n - 2), min_dist=0.0,
                            metric="cosine", random_state=self.seed, n_jobs=1,
                            compatibility_layout=True),
            hdbscan_model=HDBSCAN(min_cluster_size=max(2, min(self.min_topic_size, n // 2)),
                                  metric="euclidean", cluster_selection_method="eom"),
            vectorizer_model=CountVectorizer(token_pattern=r"(?u)\b[^\W\d_]{3,}\b", stop_words=TOPIC_STOPWORDS),
            nr_topics=self.n_topics, calculate_probabilities=False, verbose=True)
        raw, _ = model.fit_transform(texts, embeddings=X)
        raw = np.asarray(raw)
        sizes = pd.Series(raw[raw >= 0]).value_counts()
        rank = {t: i + 1 for i, t in enumerate(sizes.index)}
        rank[-1] = NO_TOPIC_CLUSTER
        words = {}
        for t, r in rank.items():
            if t >= 0:
                top = model.get_topic(t) or []
                words[r] = [w for w, _ in top if w][:4]
        return np.array([rank[t] for t in raw]), words

    def umap_2d(self, X):
        """Posição 2D do bertopic: UMAP (a mesma família da redução que acha os grupos)."""
        from umap import UMAP
        n = len(X)
        if n < 4:
            return np.zeros((n, 2))
        return UMAP(n_components=2, n_neighbors=min(15, n - 1), min_dist=0.1, metric="cosine",
                    random_state=self.seed, n_jobs=1, compatibility_layout=True).fit_transform(X)

    def _bertopic(self, out, X, texts):
        log(f"embeddings: BERTopic (menor grupo = {self.min_topic_size} códigos"
            f"{f', juntando até {self.n_topics} grupos' if self.n_topics else ''})")
        cluster, words = self.topics(X, texts)
        out["cluster"] = cluster
        # distância ao centro do grupo (vazia no grupo 0)
        centers = pd.DataFrame(X).groupby(cluster).transform("mean").to_numpy()
        out["distancia_centro"] = np.where(cluster == NO_TOPIC_CLUSTER, np.nan,
                                           np.linalg.norm(X - centers, axis=1))
        rep = (out[cluster != NO_TOPIC_CLUSTER].sort_values("distancia_centro")
               .drop_duplicates("cluster").set_index("cluster")["procedimento"])
        names = {c: f"{c}: {' · '.join(w) if w else str(rep.get(c, ''))[:45]}" for c, w in words.items()}
        names[NO_TOPIC_CLUSTER] = f"{NO_TOPIC_CLUSTER}: sem tópico (não se encaixa)"
        log(f"embeddings: {len(words)} grupos, {int((cluster == NO_TOPIC_CLUSTER).sum())} códigos sem tópico; "
            "projetando em 2D (UMAP)")
        return self.umap_2d(X), out["cluster"].map(names)

    # ---------------------------------------------------------------- comum
    @staticmethod
    def flag_outliers(out):
        """z robusto do log10 do preço dentro do grupo: (log - mediana) / (1,4826 x MAD), com piso. O grupo 0
        (sem tópico, só no bertopic) não é um grupo: ninguém destoa nele."""
        priced = (out["preco_unitario"] > 0) & (out["cluster"] != NO_TOPIC_CLUSTER)
        logp = np.log10(out["preco_unitario"].where(priced))
        grouped = logp.groupby(out["cluster"])
        med = grouped.transform("median")
        mad = (logp - med).abs().groupby(out["cluster"]).transform("median")
        n = grouped.transform("count")
        z = (logp - med) / np.maximum(1.4826 * mad, MAD_FLOOR)
        z = z.where(n >= MIN_PRICED_IN_CLUSTER)
        out["z_preco_cluster"] = z
        out["razao_preco_cluster"] = out["preco_unitario"] / 10 ** med
        out["destoa"] = z.gt(OUTLIER_Z)
        return out

    def build(self, catalog, X, texts):
        """catalog: 1 linha por código; X: os vetores (mesma ordem); texts: as descrições."""
        out = catalog.reset_index(drop=True).copy()
        if self.clustering == "kmeans":
            xy, names = self._kmeans(out, X)
        else:
            xy, names = self._bertopic(out, X, texts)
        out["cluster_nome"] = names
        out["x"], out["y"] = xy[:, 0], xy[:, 1]
        log("embeddings: marcando os que destoam no preço")
        return self.flag_outliers(out)[PROCEDURE_EMBEDDING_COLUMNS]


def cancer_groups(layout, cancer_types):
    """{câncer: ids}: ALL_CANCERS (quem tem algum dos cânceres) e cada câncer (quem tem 2 está nos dois)."""
    cols = [f"cancer_{t}" for t in cancer_types]
    patients = pd.read_parquet(layout.patients, columns=["id_pessoa", *cols])
    flags = patients[cols].fillna(False).astype(bool)
    groups = {ALL_CANCERS: patients.loc[flags.any(axis=1), "id_pessoa"]}
    for t, col in zip(cancer_types, cols):
        groups[t] = patients.loc[flags[col], "id_pessoa"]
    return groups


def write_procedure_embeddings(layout, n_buckets, cancer_types, models=(DEFAULT_MODEL,),
                               clusterings=DEFAULT_CLUSTERINGS, n_clusters=DEFAULT_CLUSTERS,
                               min_topic_size=DEFAULT_MIN_TOPIC_SIZE, n_topics=None, seed=SEED):
    """Monta o catálogo de códigos (só os itens dos pacientes com um dos `cancer_types`) uma vez e grava um
    mapa para cada modelo x agrupamento em embeddings/<modelo>_<agrupamento>/. Os vetores de cada modelo
    são calculados uma vez só. Devolve {pasta: (mapa, manifesto)}."""
    models, clusterings = list(dict.fromkeys(models)), list(dict.fromkeys(clusterings))
    log(f"embeddings: início (modelos {models}, agrupamentos {clusterings}); lendo os pacientes com câncer")
    manifest = json.loads(layout.manifest.read_text(encoding="utf-8"))
    groups = cancer_groups(layout, cancer_types)
    cancer = groups[ALL_CANCERS]
    log(f"embeddings: {len(cancer)} pacientes com câncer ({', '.join(f'{c}: {len(i)}' for c, i in groups.items())})")
    builder = ProcedureCatalog(layout, n_buckets, groups)
    catalog = builder.build()
    texts = ProcedureVectors.texts(catalog)
    log(f"embeddings: {len(catalog)} códigos")
    results = {}
    for model in models:
        X = np.asarray(ProcedureVectors(model, seed).vectors(texts), dtype=float)
        log(f"embeddings: vetores de {model_key(model)} ok ({X.shape[1]} dimensões)")
        for clustering in clusterings:
            name = run_name(model, clustering)
            out = ProcedureEmbeddingBuilder(clustering, n_clusters, min_topic_size, n_topics, seed).build(
                catalog, X, texts)
            layout.procedure_embeddings(name).parent.mkdir(parents=True, exist_ok=True)
            out.to_parquet(layout.procedure_embeddings(name), index=False)
            builder.by_cancer.to_parquet(layout.procedure_embeddings_by_cancer(name), index=False)
            info = {
                "mapa": name, "gerado_em": datetime.now().isoformat(timespec="seconds"),
                "modelo": model_key(model), "modelo_completo": ProcedureVectors.full_name(model),
                "agrupamento": clustering,
                "n_clusters": int(out.loc[out["cluster"] != NO_TOPIC_CLUSTER, "cluster"].nunique()),
                "n_sem_topico": int((out["cluster"] == NO_TOPIC_CLUSTER).sum()),
                "parametros": ({"n_clusters": n_clusters} if clustering == "kmeans" else
                               {"min_tamanho_grupo": min_topic_size, "n_grupos_pedidos": n_topics}),
                "n_codigos": int(len(out)), "n_destoam": int(out["destoa"].sum()), "z_destoa": OUTLIER_Z,
                "semente": seed, "so_pacientes_cancer": True, "canceres": list(cancer_types),
                "n_pacientes_cancer": int(len(cancer)),
                "n_pacientes_por_cancer": {c: int(len(i)) for c, i in groups.items()},
                "custos": {"gerado_em": manifest.get("gerado_em"), "assinatura": manifest["config"]["assinatura"]},
            }
            layout.embeddings_manifest(name).write_text(json.dumps(info, indent=2, ensure_ascii=False),
                                                        encoding="utf-8")
            log(f"embeddings saved: {layout.procedure_embeddings(name)}")
            results[name] = (out, info)
    return results
