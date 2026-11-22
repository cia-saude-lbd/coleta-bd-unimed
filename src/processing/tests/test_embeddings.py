"""Embeddings dos procedimentos (main.py cost embeddings) e a aba do app de custo. Usa o método tfidf (não
baixa modelo); precisa do grupo opcional `embeddings` (scikit-learn)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from trajectories.config.storage import PROCEDURE_EMBEDDING_COLUMNS
from trajectories.domains.cost.pipeline import CostPipeline
from trajectories.domains.cost.query.embeddings import cluster_summary, outliers, procedure_map_figure
from trajectories.domains.cost.query.repository import CostRepository

pytest.importorskip("sklearn")
from trajectories.domains.cost.build.embeddings import (ProcedureEmbeddingBuilder,  # noqa: E402
                                                        write_procedure_embeddings)

APP = str(Path(__file__).resolve().parents[1] / "trajectories" / "domains" / "cost" / "interface" / "app.py")


@pytest.fixture
def cost(base_cost):
    CostPipeline(base_cost).run()
    return CostRepository(base_cost.output)


def _write(cost, n_clusters=3):
    return write_procedure_embeddings(cost.layout, cost.n_buckets, ["pulmao", "prostata", "colorretal"],
                                      method="tfidf", n_clusters=n_clusters)


def test_one_row_per_code_only_with_the_items_of_cancer_patients(cost):
    out, info = _write(cost)
    assert out.columns.tolist() == PROCEDURE_EMBEDDING_COLUMNS
    assert out["cod_prod_med"].is_unique
    patients = pd.read_parquet(cost.layout.patients)
    cols = [f"cancer_{t}" for t in ("pulmao", "prostata", "colorretal")]
    cancer = patients.loc[patients[cols].fillna(False).astype(bool).any(axis=1), "id_pessoa"]
    items = pd.concat(pd.read_parquet(f) for f in sorted(cost.layout.items_dir.glob("*.parquet")))
    items = items[items["procedimento"].notna()]
    assert (~items["id_pessoa"].isin(cancer)).any()                               # há quem fica de fora
    items = items[items["id_pessoa"].isin(cancer)]
    assert set(out["cod_prod_med"]) == set(items["cod_prod_med"].astype(str))
    assert out["n_itens"].sum() == len(items)
    assert out["custo_total"].sum() == pytest.approx(items["custo"].sum())          # sem valor conta 0
    assert info["metodo"] == "tfidf" and info["n_codigos"] == len(out)
    assert info["so_pacientes_cancer"] and info["n_pacientes_cancer"] == len(cancer)
    again, manifest = cost.procedure_embeddings()
    assert len(again) == len(out) and manifest["n_clusters"] == out["cluster"].nunique()
    assert out[["x", "y"]].notna().all().all()


def test_outlier_is_a_big_price_among_cheap_siblings():
    """O z é do log do preço dentro do cluster; só marca quem está acima, e com 5+ códigos com preço."""
    df = pd.DataFrame({"cluster": [1] * 6 + [2] * 3, "preco_unitario": [10, 11, 9, 10, 12, 500, 10, 1000, np.nan]})
    out = ProcedureEmbeddingBuilder.flag_outliers(df.copy())
    assert out["destoa"].tolist() == [False] * 5 + [True] + [False] * 3      # o cluster 2 é pequeno demais
    assert out.loc[5, "razao_preco_cluster"] == pytest.approx(500 / 10.5, rel=0.05)


def test_figure_and_tables(cost):
    out, _ = _write(cost)
    out.loc[0, "destoa"] = True
    fig = procedure_map_figure(out, "categoria", "custo_total")
    assert any(t.name == "destoa no preço do cluster" for t in fig.data)
    assert len(outliers(out)) == 1
    summary = cluster_summary(out)
    assert summary["n_codigos"].sum() == len(out)
    assert (summary["pct_categoria_principal"] <= 100).all()
    # abre na nuvem principal: a faixa do eixo fica dentro da dos pontos, com folga
    lo, hi = fig.layout.xaxis.range
    assert out["x"].min() - (hi - lo) <= lo < hi <= out["x"].max() + (hi - lo)


def test_app_tab(cost, monkeypatch):
    monkeypatch.setenv("CUSTOS_PASTA", str(cost.folder))
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    assert "Procedimentos (embeddings · teste)" in [t.label for t in at.tabs]
    assert any("cost embeddings" in i.value for i in at.info)                         # ainda não gerado
    _write(cost)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    for key, value in (("emb::cor", "Cluster (embeddings)"), ("emb::tamanho", "Nº de pacientes")):
        next(r for r in at.radio if r.key == key).set_value(value).run()
        assert not at.exception, at.exception
    assert any(s.value == "Clusters × categorias" for s in at.subheader)
