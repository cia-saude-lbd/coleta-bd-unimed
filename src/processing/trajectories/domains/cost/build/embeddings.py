"""Embeddings dos procedimentos (teste, sugestão do orientador): cada código de procedimento vira um vetor
a partir da sua descrição; os vetores são agrupados (clusters) e projetados em 2D para o gráfico do app
(cor = categoria ou cluster, tamanho = custo). Lê os procedimentos já gravados do custo (não lê as views)
e grava embeddings/procedimentos.parquet e embeddings/manifesto.json; o app só lê.

- **Só os pacientes com câncer**: os códigos, o preço, o custo, os itens e os pacientes vêm só dos itens
  dos pacientes com um dos cânceres (`cancer_types`).

- O texto é só a descrição (`procedimento`): o tipo, o rótulo e a categoria ficam de fora, para que os
  clusters venham do texto e possam ser comparados com as categorias.
- Destoa: o preço do código bem acima do preço dos outros códigos do mesmo cluster (z robusto do log do
  preço > OUTLIER_Z). São as "bolotas grandes" no meio de bolotas pequenas.
- Códigos sem descrição (ex.: -4, -6) ficam de fora: não há texto para o vetor.

Precisa do grupo opcional do Poetry: `poetry install --with embeddings`."""
import json
from datetime import datetime

import numpy as np
import pandas as pd

from trajectories.config.storage import PROCEDURE_EMBEDDING_COLUMNS
from trajectories.core.log import log

METHODS = ("sentence", "tfidf")
# sentence-transformers multilíngue (entende português); baixado na 1ª vez (~470 MB)
DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_CLUSTERS = 30
OUTLIER_Z = 3.0
MIN_PRICED_IN_CLUSTER = 5        # com menos códigos com preço no cluster, não dá para dizer quem destoa
MAD_FLOOR = 0.1                  # piso do desvio (log10): cluster de preços iguais não marca qualquer diferença
SEED = 42
READ_COLUMNS = ["id_pessoa", "cod_prod_med", "procedimento", "tipo", "rotulo", "categoria", "custo"]
TEXT_COLUMNS = ["procedimento", "tipo", "rotulo", "categoria"]


def _weighted_median(values, weights):
    order = np.argsort(values)
    v, w = np.asarray(values)[order], np.asarray(weights)[order]
    return float(v[np.searchsorted(np.cumsum(w), w.sum() / 2)])


class ProcedureCatalog:
    """1 linha por código de procedimento usado nos pacientes com câncer, somando os buckets de
    procedimentos/. Cada paciente está num bucket só, então os pacientes de cada bucket se somam."""

    def __init__(self, layout, n_buckets, cancer_patients):
        self.layout = layout
        self.n_buckets = int(n_buckets)
        self.cancer_patients = set(cancer_patients)

    def build(self):
        sums, texts, prices = [], [], []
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
            g = d.groupby("cod_prod_med")
            sums.append(pd.DataFrame({"n_itens": g.size(), "n_itens_com_valor": g["custo"].count(),
                                      "custo_total": g["custo"].sum(), "n_pacientes": g["id_pessoa"].nunique()}))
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
        return out.rename_axis("cod_prod_med").reset_index()


class ProcedureEmbeddingBuilder:
    """Descrição -> vetor -> cluster (KMeans) e posição 2D (t-SNE), e quem destoa no preço do cluster."""

    def __init__(self, method="sentence", model=DEFAULT_MODEL, n_clusters=DEFAULT_CLUSTERS, seed=SEED):
        if method not in METHODS:
            raise ValueError(f"method must be one of {METHODS}")
        self.method, self.model, self.n_clusters, self.seed = method, model, int(n_clusters), seed

    @staticmethod
    def texts(catalog):
        return catalog["procedimento"].astype(str).str.lower().str.split().str.join(" ").tolist()

    def vectors(self, texts):
        """1 vetor por texto, de norma 1 (a distância euclidiana fica equivalente à do cosseno)."""
        from sklearn.preprocessing import normalize
        if self.method == "sentence":
            log(f"embeddings: carregando o modelo {self.model} (na 1ª vez baixa ~470 MB)")
            from sentence_transformers import SentenceTransformer
            encoder = SentenceTransformer(self.model)
            log(f"embeddings: calculando os vetores de {len(texts)} descrições")
            return encoder.encode(texts, batch_size=256, normalize_embeddings=True, show_progress_bar=True)
        from sklearn.decomposition import TruncatedSVD
        from sklearn.feature_extraction.text import TfidfVectorizer
        X = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True,
                            strip_accents="unicode").fit_transform(texts)
        k = max(2, min(100, X.shape[1] - 1, X.shape[0] - 1))
        return normalize(TruncatedSVD(k, random_state=self.seed).fit_transform(X))

    def project(self, X):
        """Posição 2D: t-SNE (depois de reduzir a 50 dimensões com PCA, o usual). Com muito poucos
        códigos, só o PCA."""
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
        """KMeans nos vetores. Os clusters são numerados do maior (1) para o menor."""
        from sklearn.cluster import KMeans
        k = max(1, min(self.n_clusters, len(X)))
        km = KMeans(k, n_init=10, random_state=self.seed).fit(X)
        dist = np.linalg.norm(X - km.cluster_centers_[km.labels_], axis=1)
        sizes = pd.Series(km.labels_).value_counts()
        rank = {c: i + 1 for i, c in enumerate(sizes.index)}
        return np.array([rank[c] for c in km.labels_]), dist

    @staticmethod
    def flag_outliers(out):
        """z robusto do log10 do preço dentro do cluster: (log - mediana) / (1,4826 x MAD), com piso."""
        logp = np.log10(out["preco_unitario"].where(out["preco_unitario"] > 0))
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

    def build(self, catalog):
        out = catalog.reset_index(drop=True).copy()
        log(f"embeddings: {len(out)} códigos ({self.method})")
        X = np.asarray(self.vectors(self.texts(out)), dtype=float)
        log(f"embeddings: vetores ok ({X.shape[1]} dimensões); agrupando em {self.n_clusters} clusters (KMeans)")
        out["cluster"], out["distancia_centro"] = self.clusters(X)
        log("embeddings: clusters ok; projetando em 2D")
        xy = self.project(X)
        log("embeddings: projeção 2D ok; marcando os que destoam no preço")
        out["x"], out["y"] = xy[:, 0], xy[:, 1]
        # o nome do cluster: a descrição do código mais perto do centro
        rep = out.loc[out.groupby("cluster")["distancia_centro"].idxmin(), ["cluster", "procedimento"]]
        names = {c: f"{c}: {str(p)[:45]}" for c, p in zip(rep["cluster"], rep["procedimento"])}
        out["cluster_nome"] = out["cluster"].map(names)
        out = self.flag_outliers(out)
        return out[PROCEDURE_EMBEDDING_COLUMNS]


def write_procedure_embeddings(layout, n_buckets, cancer_types, method="sentence", model=DEFAULT_MODEL,
                               n_clusters=DEFAULT_CLUSTERS, seed=SEED):
    """Monta o catálogo de códigos (só os itens dos pacientes com um dos `cancer_types`), calcula os
    embeddings e grava embeddings/ no processamento de custo."""
    log(f"embeddings: início ({method}); lendo os pacientes com câncer")
    manifest = json.loads(layout.manifest.read_text(encoding="utf-8"))
    cancer_cols = [f"cancer_{t}" for t in cancer_types]
    patients = pd.read_parquet(layout.patients, columns=["id_pessoa", *cancer_cols])
    cancer = patients.loc[patients[cancer_cols].fillna(False).astype(bool).any(axis=1), "id_pessoa"]
    log(f"embeddings: {len(cancer)} pacientes com câncer")
    catalog = ProcedureCatalog(layout, n_buckets, cancer).build()
    out = ProcedureEmbeddingBuilder(method, model, n_clusters, seed).build(catalog)
    layout.procedure_embeddings.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(layout.procedure_embeddings, index=False)
    info = {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "metodo": method, "modelo": model if method == "sentence" else "tf-idf (3 a 5 caracteres) + SVD",
        "n_clusters": int(out["cluster"].nunique()), "n_codigos": int(len(out)),
        "n_destoam": int(out["destoa"].sum()), "z_destoa": OUTLIER_Z, "semente": seed,
        "so_pacientes_cancer": True, "canceres": list(cancer_types), "n_pacientes_cancer": int(len(cancer)),
        "custos": {"gerado_em": manifest.get("gerado_em"), "assinatura": manifest["config"]["assinatura"]},
    }
    layout.embeddings_manifest.write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"embeddings saved: {layout.procedure_embeddings}")
    return out, info
