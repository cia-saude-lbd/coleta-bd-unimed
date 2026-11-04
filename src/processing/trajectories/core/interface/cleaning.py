"""Aba Limpeza dos dados, igual nos dois apps (textos em português): métricas, o funil da view
até as linhas finais, as dimensões do paciente, os grupos e as colunas removidas."""
import pandas as pd
import streamlit as st

from trajectories.core.formatting import br_number, thousands
from trajectories.core.interface.tables import styled


def cleaning_tab(cs, man, columns, final_help, extra_metrics=()):
    """cs: um CleaningSummary; columns: o construtor de column_config do app (tooltips);
    extra_metrics: [(label, value, help)] exibidas depois das padrão."""
    funnel = cs.funnel()
    read = int(funnel["restantes"].iloc[0])
    months = man.get("competencias", [])
    metrics = [(f"Linhas lidas ({cs.VIEW})", thousands(read), None),
               (cs.FINAL_LABEL, thousands(cs.final_rows), final_help),
               ("Aproveitamento", br_number(100 * cs.final_rows / max(1, read), 1, suffix="%"), None),
               ("Pacientes", thousands(man.get('n_pacientes', 0)), None),
               *extra_metrics]
    for col, (label, value, tip) in zip(st.columns(len(metrics)), metrics):
        col.metric(label, value, help=tip)
    st.caption(f"Processado em {man['gerado_em']} · {len(months)} competências "
               f"({months[0] if months else '-'} a {months[-1] if months else '-'}) · período "
               f"{man['config']['data_inicio']} a {man['config']['data_fim']} · regras {man['config']['assinatura']}")

    st.subheader(f"Do {cs.VIEW} aos {cs.FINAL_LABEL.split()[0].lower()}")
    st.plotly_chart(cs.funnel_figure(), width="stretch")
    fmt = {"removidas": "inteiro", "restantes": "inteiro", "% removidas": "pct"}
    st.dataframe(styled(funnel, fmt), hide_index=True, width="stretch", column_config=columns(funnel, formats=fmt))

    st.subheader("Dimensões do paciente")
    st.caption("pessoa, DRG e comorbidades: o que foi descartado ou colapsado ao montar "
               "1 linha por paciente")
    dim = cs.dimensions()
    st.dataframe(dim, width="stretch", column_config=columns(
        dim, pessoa="Contadores da view pessoa",
        drg="Contadores da view drg", comorbidades="Contadores da view comorbidades"))

    st.subheader("Grupos de pacientes")
    groups = cs.groups()
    fmt = {"pacientes": "inteiro", "%": "pct"}
    st.dataframe(styled(groups, fmt), hide_index=True, width="stretch", column_config=columns(
        groups, formats=fmt,
        pacientes="Nº de pacientes no grupo", **{"%": "% do total de pacientes"}))

    if cs.removed_columns:
        st.subheader("Colunas removidas (sem informação)")
        rem = pd.DataFrame([(o, c, m) for o, cols in cs.removed_columns.items()
                            for c, m in cols.items()], columns=["view", "coluna", "motivo"])
        st.dataframe(rem, hide_index=True, width="stretch",
                     column_config=columns(rem, motivo="Por que a coluna foi removida"))
    others = cs.others()
    if len(others):
        with st.expander("Outros contadores"):
            others = others.to_frame()
            st.dataframe(others, width="stretch",
                         column_config=columns(others, n="Contagem registrada no processamento"))
