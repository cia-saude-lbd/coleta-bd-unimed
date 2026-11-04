"""Cards no topo da aba Paciente (st.metric), nos dois apps. Fonte menor e quebra de linha em vez de
"...": nomes longos como cancer_com_sentinela aparecem inteiros. Números com milhar em ponto."""
import streamlit as st

from trajectories.core.formatting import thousands  # noqa: F401  (os apps importam daqui)

CSS = """<style>
[data-testid="stMetricValue"], [data-testid="stMetricValue"] > div {
    font-size: 1.5rem; white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere;
}
</style>"""


def metric_cards(cards, fmt=str):
    """cards: {rótulo: valor}; fmt(rótulo, valor) -> texto do card."""
    st.markdown(CSS, unsafe_allow_html=True)
    for col, (label, value) in zip(st.columns(len(cards)), cards.items()):
        col.metric(label, fmt(label, value))
