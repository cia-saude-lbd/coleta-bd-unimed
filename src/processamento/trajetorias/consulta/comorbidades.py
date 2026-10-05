"""Comorbidades do paciente como linha do tempo, para comparar com a trajetória de eventos.

A view comorbidades (não documentada no dicionário) mistura duas coisas, por dsc_origem:
  RCS      comorbidades: dsc_comorbidade, dat_evento (data clínica), dsc_classificacao (OURO/PRATA/BRONZE)
  CUIDADO  programas de cuidado: codigo + atributos (JSON), sem comorbidade nem dat_evento
Só as comorbidades entram na linha do tempo. data_atualizacao é a data de atualização do
registro (não clínica) e é ignorada."""
import pandas as pd

# Entre várias colunas de data, a primeira cujo nome contém um destes trechos vem primeiro.
PREFERENCIA_DATA = ("evento", "diag", "inicio", "ini_", "registro", "identific", "cadastro", "inclusao")
IGNORAR_DATA = ("atualiz",)          # data de atualização do registro, não do fato clínico
COL_CLASSIFICACAO = "dsc_classificacao"
MESES_ANTES = 24             # faixa destacada antes do sentinela (a mesma do Sankey)


def colunas_de_data(df):
    """Colunas que são (ou parecem) datas e têm algum valor válido, na ordem de preferência."""
    cols = []
    for c in df.columns:
        if c in ("id_pessoa", "bucket") or any(t in str(c) for t in IGNORAR_DATA):
            continue
        if pd.api.types.is_datetime64_any_dtype(df[c]) or str(c).startswith("dat_"):
            if pd.to_datetime(df[c], errors="coerce").notna().any():
                cols.append(c)
    return sorted(cols, key=lambda c: next((i for i, p in enumerate(PREFERENCIA_DATA) if p in str(c)),
                                           len(PREFERENCIA_DATA)))


def coluna_descricao(df):
    candidatas = (["dsc_comorbidade"] + [c for c in df.columns if str(c).startswith("dsc_")]
                  + [c for c in df.columns if str(c).startswith("cod_")])
    return next((c for c in candidatas if c in df.columns), None)


def linha_do_tempo(df, col_data, col_desc=None):
    """(data, comorbidade, classificacao) de cada comorbidade com data válida, em ordem de data.
    Linhas sem comorbidade (programas de cuidado) ficam de fora."""
    out = pd.DataFrame({
        "data": pd.to_datetime(df[col_data], errors="coerce").dt.normalize(),
        "comorbidade": df[col_desc].astype("string") if col_desc else "comorbidade",
        "classificacao": (df[COL_CLASSIFICACAO].astype("string").fillna("-") if COL_CLASSIFICACAO in df
                          else "-"),
    })
    out = out.dropna(subset=["data", "comorbidade"])
    return out.drop_duplicates().sort_values("data").reset_index(drop=True)


def figura_comparada(t, comorb, granularidade="mês", rotulos=None, top=5, inicio=None, fim=None,
                     expandir=True):
    """Dois painéis com o mesmo eixo de tempo: em cima a trajetória (eventos por período), embaixo
    uma raia por comorbidade com a data de cada registro. Sentinela atravessa os dois painéis e os
    MESES_ANTES meses antes dele ficam sombreados. expandir=True: o eixo cobre também comorbidades
    fora do período dos eventos."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    s = t.serie(granularidade, rotulos, top)
    if inicio is not None:
        s = s[s.index >= pd.Timestamp(inicio)]
    if fim is not None:
        s = s[s.index <= pd.Timestamp(fim)]
    nomes = comorb.groupby("comorbidade")["data"].min().sort_values().index.tolist()   # 1ª registrada em cima
    # alturas em pixels: painel de cima, vão (eixo + legenda dos eventos + título de baixo), painel de baixo
    alt_cima, vao, alt_baixo = 330, 140, max(150, 34 * len(nomes) + 50)
    area = alt_cima + vao + alt_baixo
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=vao / area,
                        row_heights=[alt_cima, alt_baixo],
                        subplot_titles=(f"Trajetória — eventos por {granularidade}",
                                        "Comorbidades — data de cada registro"))

    for c in s.columns:
        total = c == "total"
        fig.add_trace(go.Scatter(x=s.index, y=s[c], name=c, mode="lines+markers", legend="legend",
                                 line=dict(width=3 if total else 1.5, color="#444" if total else None,
                                           dash="dot" if total else "solid")), row=1, col=1)

    if len(comorb):
        # raia: linha fina do 1º ao último registro de cada comorbidade
        ext = comorb.groupby("comorbidade")["data"].agg(["min", "max"])
        xs, ys = [], []
        for nome, (ini, fi) in ext.iterrows():
            xs += [ini, fi, None]
            ys += [nome, nome, None]
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="rgba(150,150,150,0.5)", width=6),
                                 hoverinfo="skip", showlegend=False), row=2, col=1)
        sent = t.sentinela
        # cores fora da paleta das linhas de eventos e que não lembram OURO/PRATA (a classificação);
        # cheio = antes do sentinela, vazado = depois
        fases = ([("registrada antes do sentinela", comorb["data"] < sent, "#17becf", "diamond"),
                  ("registrada depois do sentinela", comorb["data"] >= sent, "#d62790", "diamond-open")]
                 if sent is not None else [("comorbidade", pd.Series(True, index=comorb.index), "#17becf", "diamond")])
        for nome, m, cor, simbolo in fases:
            pts = comorb[m]
            if len(pts):
                fig.add_trace(go.Scatter(
                    x=pts["data"], y=pts["comorbidade"], mode="markers", name=nome, legend="legend2",
                    customdata=pts[["classificacao"]].to_numpy(),
                    marker=dict(symbol=simbolo, size=13, color=cor, line=dict(color=cor, width=2)),
                    hovertemplate="<b>%{y}</b><br>%{x|%d/%m/%Y}<br>classificação: %{customdata[0]}"
                                  "<extra></extra>"), row=2, col=1)

    sent = t.sentinela
    if sent is not None:
        fig.add_vrect(x0=sent - pd.DateOffset(months=MESES_ANTES), x1=sent, row="all", col=1,
                      fillcolor="red", opacity=0.06, line_width=0, layer="below")
        fig.add_vline(x=sent, row="all", col=1, line_dash="dash", line_color="red")
        # rótulos dentro do painel de cima (fora dele colidem com o título)
        fig.add_annotation(x=sent, y=0.99, xref="x", yref="y domain", text=" sentinela", showarrow=False,
                           font=dict(color="red"), xanchor="left", yanchor="top")
        fig.add_annotation(x=sent, y=0.91, xref="x", yref="y domain", text=f"◀ {MESES_ANTES} meses antes",
                           showarrow=False, font=dict(color="rgba(220,80,80,0.9)", size=11),
                           xanchor="right", yanchor="top")

    # folga de ~1 mês antes do 1º ponto: sem ela, eventos num só mês ficam colados na borda
    x0 = s.index.min() - pd.Timedelta(days=31) if len(s) else (comorb["data"].min() if len(comorb) else None)
    x1 = s.index.max() + pd.Timedelta(days=31) if len(s) else (comorb["data"].max() if len(comorb) else None)
    if expandir and len(comorb):
        x0 = min(x0, comorb["data"].min() - pd.Timedelta(days=31))
        x1 = max(x1, comorb["data"].max() + pd.Timedelta(days=31))
    if x0 is not None:
        fig.update_xaxes(range=[x0, x1])
    fig.update_xaxes(tickformat="%m/%Y" if granularidade == "mês" else "%d/%m/%Y", showticklabels=True,
                     row=1, col=1)
    fig.update_xaxes(tickformat="%m/%Y" if granularidade == "mês" else "%d/%m/%Y", row=2, col=1)
    fig.update_yaxes(title_text="eventos", row=1, col=1)
    fig.update_yaxes(categoryorder="array", categoryarray=list(reversed(nomes)), row=2, col=1)
    fundo_cima = fig.layout.yaxis.domain[0]                      # base do painel de cima
    fig.update_layout(
        height=area + 40 + 90, hovermode="closest", margin=dict(l=10, r=10, t=40, b=90),
        legend=dict(orientation="h", x=0, xanchor="left", y=fundo_cima - 35 / area, yanchor="top",
                    title=dict(text="Eventos: ")),
        legend2=dict(orientation="h", x=0, xanchor="left", y=-35 / area, yanchor="top",
                     title=dict(text="Comorbidades: ")),
    )
    return fig


# Programas de cuidado (origem CUIDADO): os detalhes vêm num JSON em `atributos`.
CHAVES_DATA_PROGRAMA = ("DatAtendimento", "DataEntrada", "DataMarcacao", "DatPrimeiroCid", "DataDocumento",
                        "DataAbertura")
CHAVES_FORA = ("NumeroProcesso",)                  # nº de processo judicial: não é dado clínico


def _json(texto):
    import json
    try:
        d = json.loads(texto)
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def separar(df, sentinela=None):
    """Linhas da view -> (comorbidades, programas de cuidado), cada uma numa tabela legível.
    comorbidades: data, comorbidade, classificacao, mes_relativo_sentinela.
    programas: programa, data, cid, lesao_orgao_alvo, categoria_lesao, data_lesao,
    atencao_domiciliar, outros (demais atributos)."""
    import re
    import numpy as np
    from .repositorio import DIAS_POR_MES

    if "dsc_comorbidade" not in df:                          # paciente sem nenhum registro
        df = df.assign(dsc_comorbidade=pd.Series(dtype="string"))
    tem_desc = df["dsc_comorbidade"].notna() if "dsc_comorbidade" in df else pd.Series(False, index=df.index)
    com = df[tem_desc]
    col_data = (colunas_de_data(com) or [None])[0]
    comorb = pd.DataFrame({
        "data": pd.to_datetime(com[col_data], errors="coerce") if col_data else pd.NaT,
        "comorbidade": com["dsc_comorbidade"].astype("string"),
        "classificacao": com[COL_CLASSIFICACAO].astype("string") if COL_CLASSIFICACAO in com else pd.NA,
    }).sort_values("data").reset_index(drop=True)
    if sentinela is not None and pd.notna(sentinela):
        dias = (comorb["data"] - pd.Timestamp(sentinela)).dt.days
        comorb["mes_relativo_sentinela"] = np.floor(dias / DIAS_POR_MES).astype("Int64")

    prog = df[~tem_desc]
    linhas = []
    for _, r in prog.iterrows():
        a = _json(r.get("atributos"))
        cid = a.get("COD_CID") or a.get("Identificador")
        cid = cid if isinstance(cid, str) and re.fullmatch(r"[A-Z]\d{2,3}", cid.strip()) else None
        usadas = {"COD_CID", "Identificador", "ComLesao", "Categoria", "DataLesao", "FonteLesao",
                  "ParticipaAD", *CHAVES_DATA_PROGRAMA, *CHAVES_FORA}
        data = next((a[k] for k in CHAVES_DATA_PROGRAMA if a.get(k)), None)
        linhas.append({
            "programa": r.get("codigo"),
            "data": pd.to_datetime(data, errors="coerce"),
            "cid": cid,
            "lesao_orgao_alvo": {"true": "sim", "false": "não"}.get(str(a.get("ComLesao")).lower()),
            "categoria_lesao": a.get("Categoria"),
            "data_lesao": pd.to_datetime(a.get("DataLesao"), errors="coerce"),
            "atencao_domiciliar": a.get("ParticipaAD"),
            "outros": "; ".join(f"{k}: {v}" for k, v in a.items() if k not in usadas) or None,
        })
    programas = pd.DataFrame(linhas, columns=["programa", "data", "cid", "lesao_orgao_alvo", "categoria_lesao",
                                              "data_lesao", "atencao_domiciliar", "outros"])
    return comorb, programas.sort_values(["data", "programa"], na_position="last").reset_index(drop=True)
