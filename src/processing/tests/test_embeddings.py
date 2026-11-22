"""Embeddings dos procedimentos (main.py cost embeddings) e a aba do app de custo. Usa o modelo tfidf (não
baixa modelo); precisa do grupo opcional `embeddings` (scikit-learn, bertopic)."""
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from trajectories.config.storage import (NO_TOPIC_CLUSTER, PROCEDURE_BY_CANCER_COLUMNS,
                                         PROCEDURE_EMBEDDING_COLUMNS)
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.embeddings import (cluster_summary, compare_runs, for_cancer, outliers,
                                                        procedure_map_figure, purity)
from trajectories.domains.cost.query.repository import CostRepository

pytest.importorskip("sklearn")
from trajectories.domains.cost.build.embeddings import (ProcedureEmbeddingBuilder, ProcedureVectors,  # noqa: E402
                                                        model_key, run_name, write_procedure_embeddings)

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "cost" / "interface" / "app.py")
CANCERS = ["pulmao", "prostata", "colorretal"]


@pytest.fixture
def cost(base_cost):
    CostPipeline(base_cost).run()
    return CostRepository(base_cost.output)


def _write(cost, clusterings=("kmeans",), n_clusters=3, **kw):
    return write_procedure_embeddings(cost.layout, cost.n_buckets, CANCERS, models=("tfidf",),
                                      clusterings=clusterings, n_clusters=n_clusters, **kw)


def _one(cost, **kw):
    return next(iter(_write(cost, **kw).values()))


def test_one_row_per_code_only_with_the_items_of_cancer_patients(cost):
    out, info = _one(cost)
    assert out.columns.tolist() == PROCEDURE_EMBEDDING_COLUMNS
    assert out["cod_prod_med"].is_unique
    patients = pd.read_parquet(cost.layout.patients)
    cols = [f"cancer_{t}" for t in CANCERS]
    cancer = patients.loc[patients[cols].fillna(False).astype(bool).any(axis=1), "id_pessoa"]
    items = pd.concat(pd.read_parquet(f) for f in sorted(cost.layout.items_dir.glob("*.parquet")))
    items = items[items["procedimento"].notna()]
    assert (~items["id_pessoa"].isin(cancer)).any()                               # há quem fica de fora
    items = items[items["id_pessoa"].isin(cancer)]
    assert set(out["cod_prod_med"]) == set(items["cod_prod_med"].astype(str))
    assert out["n_itens"].sum() == len(items)
    assert out["custo_total"].sum() == pytest.approx(items["custo"].sum())          # sem valor conta 0
    assert info["modelo"] == "tfidf" and info["agrupamento"] == "kmeans" and info["n_codigos"] == len(out)
    assert info["so_pacientes_cancer"] and info["n_pacientes_cancer"] == len(cancer)
    assert out[["x", "y"]].notna().all().all()


def test_each_cancer_has_its_own_numbers_and_the_map_filters_by_it(cost):
    out, _ = _one(cost)
    by = cost.procedure_embeddings_by_cancer("tfidf_kmeans")
    assert by.columns.tolist() == PROCEDURE_BY_CANCER_COLUMNS
    # os 3 juntos = o mapa inteiro
    all3 = by[by["cancer"] == "3 cânceres"].set_index("cod_prod_med")
    pd.testing.assert_series_equal(all3["custo_total"].sort_index(),
                                   out.set_index("cod_prod_med")["custo_total"].sort_index(), check_names=False)
    patients = pd.read_parquet(cost.layout.patients)
    items = pd.concat(pd.read_parquet(f) for f in sorted(cost.layout.items_dir.glob("*.parquet")))
    items = items[items["procedimento"].notna()]
    for cancer in CANCERS:
        ids = patients.loc[patients[f"cancer_{cancer}"].fillna(False).astype(bool), "id_pessoa"]
        mine = items[items["id_pessoa"].isin(ids)]
        view = for_cancer(out, by, cancer)
        assert view.columns.tolist() == out.columns.tolist()
        assert set(view["cod_prod_med"]) == set(mine["cod_prod_med"].astype(str))
        assert view["n_itens"].sum() == len(mine)
        assert view["custo_total"].sum() == pytest.approx(mine["custo"].sum())
        # o grupo, a posição e o preço são os do mapa inteiro
        same = out.set_index("cod_prod_med").loc[view["cod_prod_med"]]
        assert (same["cluster"].to_numpy() == view["cluster"].to_numpy()).all()
        assert np.allclose(same["x"], view["x"])
    assert for_cancer(out, None, "pulmao") is out


def test_one_map_per_model_and_clustering(cost):
    results = _write(cost, clusterings=("kmeans", "bertopic"), min_topic_size=2)
    assert set(results) == {"tfidf_kmeans", "tfidf_bertopic"}
    runs = cost.embedding_runs()
    assert set(runs) == set(results)
    for name in results:
        df, info = cost.procedure_embeddings(name)
        assert len(df) == len(results[name][0]) and info["mapa"] == name
    bert, info = results["tfidf_bertopic"]
    assert info["n_clusters"] == bert.loc[bert["cluster"] != NO_TOPIC_CLUSTER, "cluster"].nunique()
    assert info["n_sem_topico"] == (bert["cluster"] == NO_TOPIC_CLUSTER).sum()
    table = compare_runs({n: cost.procedure_embeddings(n) for n in runs})
    assert set(table["agrupamento"]) == {"kmeans", "bertopic"}


def test_bertopic_finds_the_groups_and_names_them_by_their_words():
    """3 famílias de descrições: o bertopic acha os grupos sem saber quantos são e dá nome com as palavras."""
    rng = np.random.default_rng(0)
    families = {"sutura": "fio sutura nylon agulha {} cm", "cateter": "cateter venoso central lumen {} fr",
                "hemograma": "hemograma completo plaquetas contagem {}"}
    texts = [t.format(rng.integers(1, 99)) for t in families.values() for _ in range(40)]
    catalog = pd.DataFrame({"cod_prod_med": [str(i) for i in range(len(texts))], "procedimento": texts,
                            "tipo": "x", "rotulo": "x", "categoria": "x", "n_itens": 1, "n_itens_com_valor": 1,
                            "n_pacientes": 1, "custo_total": 1.0, "preco_unitario": 10.0})
    X = ProcedureVectors("tfidf").vectors(texts)
    out = ProcedureEmbeddingBuilder("bertopic", min_topic_size=10).build(catalog, X, texts)
    groups = out[out["cluster"] != NO_TOPIC_CLUSTER]
    assert groups["cluster"].nunique() >= 3
    for word in families:                    # cada família é (quase toda) um grupo com o nome dela
        named = groups[groups["cluster_nome"].str.contains(word)]
        assert len(named) >= 30
        assert named["procedimento"].str.contains(word).mean() > 0.9
    assert out.loc[out["cluster"] == NO_TOPIC_CLUSTER, "distancia_centro"].isna().all()
    assert purity(out.assign(categoria=[t.split()[0] for t in texts])) > 0.9


def test_model_names():
    assert model_key("e5") == "e5" and model_key("tfidf") == "tfidf"
    assert model_key("neuralmind/bert-base-portuguese-cased") == "bert-base-portuguese-cased"
    assert run_name("bge-m3", "bertopic") == "bge-m3_bertopic"


def test_outlier_is_a_big_price_among_cheap_siblings():
    """O z é do log do preço dentro do grupo; só marca quem está acima, com 5+ códigos com preço, e nunca no
    grupo 0 (sem tópico)."""
    df = pd.DataFrame({"cluster": [1] * 6 + [2] * 3 + [0] * 6,
                       "preco_unitario": [10, 11, 9, 10, 12, 500, 10, 1000, np.nan, 10, 11, 9, 10, 12, 500]})
    out = ProcedureEmbeddingBuilder.flag_outliers(df.copy())
    assert out["destoa"].tolist() == [False] * 5 + [True] + [False] * 9          # o grupo 2 é pequeno demais
    assert out.loc[5, "razao_preco_cluster"] == pytest.approx(500 / 10.5, rel=0.05)


def test_figure_and_tables(cost):
    out, _ = _one(cost)
    out.loc[0, "destoa"] = True
    fig = procedure_map_figure(out, "categoria", "custo_total")
    assert not any(t.name == "preço fora do normal do grupo" for t in fig.data)      # sem anel no gráfico
    assert len(outliers(out)) == 1
    summary = cluster_summary(out)
    assert summary["n_codigos"].sum() == len(out)
    assert (summary["pct_categoria_principal"] <= 100).all()
    # abre na nuvem principal: a faixa do eixo fica dentro da dos pontos, com folga
    lo, hi = fig.layout.xaxis.range
    assert out["x"].min() - (hi - lo) <= lo < hi <= out["x"].max() + (hi - lo)
    # o grupo 0 (sem tópico) sai em cinza quando a cor é o grupo
    out.loc[:1, ["cluster", "cluster_nome"]] = [NO_TOPIC_CLUSTER, "0: sem tópico (não se encaixa)"]
    fig = procedure_map_figure(out, "cluster_nome", "preco_unitario")
    assert next(t for t in fig.data if t.name.startswith("0: sem tópico")).marker.color == "#5f5f5f"


def _maps(at):
    return {c.key for c in at.get("plotly_chart") if (c.key or "").startswith("emb::")}


def test_app_tab(cost, monkeypatch):
    monkeypatch.setenv("CUSTOS_PASTA", str(cost.folder))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    assert "Grupos de procedimentos" in [t.label for t in at.tabs]
    assert any("cost embeddings" in i.value for i in at.info)                         # ainda não gerado
    # rodadas separadas se acumulam: kmeans numa, bertopic noutra, e um 2º modelo (cópia com outro nome,
    # para não baixar modelo no teste) só com kmeans
    _write(cost, clusterings=("kmeans",))
    _write(cost, clusterings=("bertopic",), min_topic_size=2)
    src, dst = cost.layout.embeddings_dir / "tfidf_kmeans", cost.layout.embeddings_dir / "e5_kmeans"
    shutil.copytree(src, dst)
    info = json.loads((dst / "manifesto.json").read_text(encoding="utf-8"))
    (dst / "manifesto.json").write_text(json.dumps({**info, "mapa": "e5_kmeans", "modelo": "e5",
                                                    "modelo_completo": "intfloat/multilingual-e5-base"}),
                                        encoding="utf-8")
    assert set(cost.embedding_runs()) == {"tfidf_kmeans", "tfidf_bertopic", "e5_kmeans"}
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    models = next(s for s in at.selectbox if s.key == "emb::modelo")
    assert sorted(models.options) == ["e5 (multilingual-e5-base)", "tfidf (tf-idf (3 a 5 caracteres) + SVD)"]
    for model, runs in (("e5", ["e5_kmeans"]), ("tfidf", ["tfidf_kmeans", "tfidf_bertopic"])):
        next(s for s in at.selectbox if s.key == "emb::modelo").set_value(model).run()
        assert not at.exception, at.exception
        assert len(next(s for s in at.selectbox if s.key == "emb::agrupamento").options) == len(runs)
    codes = {}
    for run in ("tfidf_kmeans", "tfidf_bertopic"):
        next(s for s in at.selectbox if s.key == "emb::agrupamento").set_value(run).run()
        assert not at.exception, at.exception
        # 2 gráficos: o dos grupos do modelo e, embaixo, o das categorias das regras
        titles = [s.value for s in at.subheader]
        assert titles.index("1. Grupos que o modelo achou na descrição (embeddings)") < titles.index(
            "2. Categorias das regras dos rótulos")
        assert _maps(at) == {"emb::mapa_grupos", "emb::mapa_categorias"}
        # "esconder os sem tópico" só existe no bertopic
        has_hide = any(c.key == "emb::sem_topico" for c in at.checkbox)
        assert has_hide == run.endswith("bertopic")
        assert any(m.label == "Sem tópico (grupo 0)" for m in at.metric) == run.endswith("bertopic")
        assert any(m.label == "Categorias" for m in at.metric)
        next(r for r in at.radio if r.key == "emb::tamanho").set_value("Nº de pacientes").run()
        assert not at.exception, at.exception
        codes[run] = next(m.value for m in at.metric if m.label.startswith("Códigos ("))
    # esconder os sem tópico tira do gráfico, mas o total de códigos é o mesmo do kmeans
    next(c for c in at.checkbox if c.key == "emb::sem_topico").check().run()
    assert not at.exception, at.exception
    assert next(m.value for m in at.metric if m.label.startswith("Códigos (")) == codes["tfidf_kmeans"]
    # ... e o gráfico de baixo (categorias) fica com os mesmos pontos do de cima: sem os sem tópico
    metric = {m.label: int(m.value.replace(".", "")) for m in at.metric
              if m.label in ("Códigos", "Sem tópico (grupo 0)") or m.label.startswith("Códigos (")}
    total = next(v for k, v in metric.items() if k.startswith("Códigos ("))
    assert metric["Códigos"] == total - metric["Sem tópico (grupo 0)"]
    next(c for c in at.checkbox if c.key == "emb::sem_topico").uncheck().run()      # volta a mostrar todos
    assert not at.exception, at.exception
    # sem filtro de categorias: esconder uma categoria é na legenda do gráfico
    assert not any(m.key == "emb::categorias" for m in at.multiselect)
    cancer = next(s for s in at.selectbox if s.key == "emb::cancer")
    labels = {"Os 3 cânceres": "3 cânceres", "Pulmão": "pulmao", "Próstata": "prostata",
              "Colorretal": "colorretal"}
    assert cancer.options[0] == "Os 3 cânceres" and len(cancer.options) >= 2     # só os que têm paciente
    assert next(c for c in at.checkbox if c.key == "emb::com_preco").value       # abre só com preço
    for label in [*cancer.options[1:], cancer.options[0]]:
        next(s for s in at.selectbox if s.key == "emb::cancer").set_value(labels[label]).run()
        assert not at.exception, at.exception
    next(c for c in at.checkbox if c.key == "emb::com_preco").uncheck().run()
    assert not at.exception, at.exception
    assert any(s.value == "Grupos × categorias" for s in at.subheader)
    assert any("Preço fora do normal do grupo" in m.value for m in at.markdown)


def test_default_writes_both_clusterings_and_bertopic_comes_first(cost):
    results = write_procedure_embeddings(cost.layout, cost.n_buckets, CANCERS, models=("tfidf",),
                                         n_clusters=3, min_topic_size=2)
    assert set(results) == {"tfidf_kmeans", "tfidf_bertopic"}
    assert next(iter(cost.embedding_runs())) == "tfidf_bertopic"


def test_same_drawing_for_both_clusterings_of_a_model(cost):
    """Mesmo modelo = mesmos vetores = mesma posição 2D: trocar o agrupamento só muda as cores."""
    results = _write(cost, clusterings=("kmeans", "bertopic"), min_topic_size=2)
    km = results["tfidf_kmeans"][0].set_index("cod_prod_med")
    bt = results["tfidf_bertopic"][0].set_index("cod_prod_med").loc[km.index]
    assert np.allclose(km[["x", "y"]], bt[["x", "y"]])
    assert results["tfidf_kmeans"][1]["projecao_2d"] == results["tfidf_bertopic"][1]["projecao_2d"]
