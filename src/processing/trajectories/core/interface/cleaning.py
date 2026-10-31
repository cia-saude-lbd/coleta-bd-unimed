"""Limpeza dos dados tab, the same in both apps (texts in Portuguese): metrics, the funnel from the
view to the final rows, the patient dimensions, the groups and the removed columns."""
import pandas as pd
import streamlit as st


def cleaning_tab(cs, man, columns, final_help, extra_metrics=()):
    """cs: a CleaningSummary; columns: the app's column_config builder (tooltips);
    extra_metrics: [(label, value, help)] shown after the standard ones."""
    funnel = cs.funnel()
    read = int(funnel["restantes"].iloc[0])
    months = man.get("competencias", [])
    metrics = [(f"Linhas lidas ({cs.VIEW})", f"{read:,}", None),
               (cs.FINAL_LABEL, f"{cs.final_rows:,}", final_help),
               ("Aproveitamento", f"{100 * cs.final_rows / max(1, read):.1f}%", None),
               ("Pacientes", f"{man.get('n_pacientes', 0):,}", None),
               *extra_metrics]
    for col, (label, value, tip) in zip(st.columns(len(metrics)), metrics):
        col.metric(label, value, help=tip)
    st.caption(f"Processado em {man['gerado_em']} · {len(months)} competências "
               f"({months[0] if months else '-'} a {months[-1] if months else '-'}) · período "
               f"{man['config']['data_inicio']} a {man['config']['data_fim']} · regras {man['config']['assinatura']}")

    st.subheader(f"Do {cs.VIEW} aos {cs.FINAL_LABEL.split()[0].lower()}")
    st.plotly_chart(cs.funnel_figure(), width="stretch")
    st.dataframe(funnel, hide_index=True, width="stretch", column_config=columns(
        funnel, formats={"removidas": "localized", "restantes": "localized", "% removidas": "%.1f%%"}))

    st.subheader("Dimensões do paciente")
    st.caption("pessoa, endereço, DRG e comorbidades: o que foi descartado ou colapsado ao montar "
               "1 linha por paciente")
    dim = cs.dimensions()
    st.dataframe(dim, width="stretch", column_config=columns(
        dim, pessoa="Contadores da view pessoa", endereco="Contadores da view endereco",
        drg="Contadores da view drg", comorbidades="Contadores da view comorbidades"))

    st.subheader("Grupos de pacientes")
    groups = cs.groups()
    st.dataframe(groups, hide_index=True, width="stretch", column_config=columns(
        groups, formats={"pacientes": "localized", "%": "%.1f%%"},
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
