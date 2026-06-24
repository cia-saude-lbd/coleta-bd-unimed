"""Remove as saidas (outputs) de todos os notebooks em src/ antes de versionar.

Use SEMPRE antes de um commit, pois as celulas de saida podem conter dados de
pacientes (PII) e identificadores de infraestrutura.

    python scripts/limpar_saidas_notebooks.py

Para automatizar de vez (depois de 'git init'), prefira o nbstripout:
    pip install nbstripout
    nbstripout --install --attributes .gitattributes
"""
import json
import glob
import os

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def limpar(caminho: str) -> int:
    nb = json.load(open(caminho, encoding="utf-8"))
    limpas = 0
    for c in nb["cells"]:
        if c.get("cell_type") == "code":
            if c.get("outputs"):
                limpas += 1
            c["outputs"] = []
            c["execution_count"] = None
            for k in ("execution", "collapsed", "scrolled"):
                c.get("metadata", {}).pop(k, None)
    nb.get("metadata", {}).pop("widgets", None)
    with open(caminho, "w", encoding="utf-8") as fh:
        json.dump(nb, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    return limpas


def main() -> None:
    padrao = os.path.join(RAIZ, "src", "**", "*.ipynb")
    for f in sorted(glob.glob(padrao, recursive=True)):
        n = limpar(f)
        print(f"{os.path.relpath(f, RAIZ)}: saidas limpas em {n} celula(s)")


if __name__ == "__main__":
    main()
