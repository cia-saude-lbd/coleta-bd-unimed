"""Preço unitário de cada código de medicamento e material, a partir das fontes públicas (sources.py).
Quem lê os códigos dos procedimentos e grava a tabela é price_table.py.

Como cada código ganha o preço, nesta ordem (o 1º que achar fica):
1. `cmed_registro`: o código é da TUSS 20 e a descrição bate com o termo da TUSS (a mesma substância).
   O registro da TUSS leva à apresentação na CMED. É o caso dos códigos com a apresentação comercial
   ("DIPIRONA SODICA 500 MG/ML SOL INJ CT 120 AMP ...").
2. `cmed_nome`: a descrição genérica da Unimed ("DIPIRONA 500MG/ML SOL INJ AMP 2ML") vira substância +
   dose + forma, e entram todas as apresentações da CMED com a mesma substância, a mesma dose e a mesma
   via. O preço é a mediana entre elas (vários laboratórios e genéricos).
3. `bps`: o resto (materiais, dietas, o que a CMED não tem) é ligado à descrição mais parecida do CATMAT
   no BPS (TF-IDF), com o mesmo item (1ª palavra) e os mesmos números (calibre, volume, tamanho). O preço
   é a mediana das compras daquele item do CATMAT.

O preço é sempre o de UMA unidade do item como a Unimed o descreve: 1 ampola, 1 comprimido, 1 frasco, 1
seringa; ou a medida do "(CADA 1 MILILITRO)", "(CADA 2 UNIDADES)", "(PACOTE COM 10 UNIDADES)". A CMED dá o
preço da embalagem: o preço da unidade é o da embalagem dividido pelo nº de unidades (ou pelo volume
total, quando a medida é o mililitro).

`preco_tabela` é o preço levado ao mês-base da inflação (rules.INFLATION_BASE_MONTH), para ficar na mesma
escala do `custo_tabela` dos procedimentos: preco_tabela = preço ÷ fator(mês do preço).

A leitura das descrições (substância, dose, via, medida, embalagem) está em parsing.py.

O que fica sem preço sai com `motivo_sem_preco`. São os candidatos naturais para uma etapa com LLM
(classe em vez de substância, como "INIBIDOR DE BOMBA DE PROTON", ou descrições muito livres)."""
import re

import numpy as np
import pandas as pd

from trajectories.core.log import log
from trajectories.domains.cost.build.inflation import inflation_table
from trajectories.domains.cost.build.drug_prices.parsing import (
    VOLUME_RE, bps_factor, description_substance, doses, normalize, numbers, package, route, specs,
    substance_key, unit_measure, unit_price)

PRICE_COLUMN = "preco_pf"          # da CMED: o PF existe para todos; o PMC não existe para os de hospital
MIN_BPS_SCORE = 0.45               # TF-IDF: abaixo disso, a descrição do CATMAT não é a mesma coisa
BPS_BAND = 0.03                    # candidatos a até 0,03 do melhor entram na mediana

PRICE_COLUMNS = ["cod_prod_med", "procedimento", "tipo", "n_itens", "fonte", "referencia", "n_candidatos",
                 "medida", "preco_unitario", "preco_min", "preco_max", "mes_preco", "preco_tabela",
                 "pontuacao", "motivo_sem_preco"]


def _summary(prices):
    prices = pd.Series(prices, dtype="float64").dropna()
    prices = prices[prices > 0]
    if prices.empty:
        return None
    return float(prices.median()), float(prices.min()), float(prices.max()), int(len(prices))


class DrugPriceMatcher:
    """Liga cada código (com a sua descrição) a um preço unitário. `sources` vem de PublicPriceSources.load() (sources.py)."""

    def __init__(self, sources, inflation_index, base_month, price_column=PRICE_COLUMN):
        self.price_column = price_column
        self.inflation = inflation_table(inflation_index, base_month).set_index("mes")["fator"]
        cmed = sources["cmed"].copy()
        cmed["apres_norm"] = cmed["apresentacao"].map(normalize)
        cmed["chave"] = cmed["substancia"].map(lambda s: substance_key(normalize(s)))
        cmed["doses"] = cmed["apres_norm"].map(lambda a: frozenset(doses(re.sub(r"\bX\s+\d.*$", "", a))))
        cmed["via"] = cmed["apres_norm"].map(route)
        self.cmed = cmed
        self.cmed_by_key = {k: g for k, g in cmed.groupby("chave")}
        self.cmed_by_registro = {k: g for k, g in cmed.groupby("registro")}
        tuss = sources["tuss20"].copy()
        tuss["chave"] = tuss["termo"].map(lambda s: substance_key(normalize(s)))
        self.tuss = tuss.set_index("codigo")
        self._prepare_bps(sources["bps"])

    # inflação: o preço do mês -> o mês-base
    def deflate(self, price, month):
        factor = self.inflation.get(pd.Timestamp(f"{month}-01"))
        return None if price is None or factor is None or pd.isna(factor) else price / factor

    def _prepare_bps(self, bps):
        bps = bps.copy()
        bps["fator"] = pd.to_datetime(bps["mes_preco"] + "-01").map(self.inflation)
        bps = bps[bps["fator"].notna()]
        bps["preco_base"] = bps["preco_unitario"] / bps["fator"]
        # só as unidades que dizem quanto vem: "CAIXA" sem o nº de unidades não serve
        bps = bps[~bps["unidade"].str.match(r"^(CAIXA|PACOTE|EMBALAGEM|KIT|CONJUNTO|JOGO|LATA|POTE|GALAO)$", na=False)]
        items = (bps.groupby(["codigo_catmat", "descricao", "unidade"])
                 .agg(preco=("preco_unitario", "median"), preco_base=("preco_base", "median"),
                      preco_min=("preco_unitario", "min"), preco_max=("preco_unitario", "max"),
                      n=("preco_unitario", "size"), mes=("mes_preco", "max"))
                 .reset_index())
        items["texto"] = items["descricao"].map(normalize)
        items["item"] = items["texto"].map(lambda t: re.split(r"[ ,:]", t)[0])
        items["numeros"] = items["texto"].map(numbers)
        items["medidas"] = items["texto"].map(specs)
        self.bps = items.reset_index(drop=True)
        self._vectorizer = None

    def _bps_vectors(self):
        if self._vectorizer is None:
            from sklearn.feature_extraction.text import TfidfVectorizer
            self._vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1, sublinear_tf=True)
            self._bps_matrix = self._vectorizer.fit_transform(self.bps["texto"])
        return self._vectorizer, self._bps_matrix

    # 1. código da TUSS 20 -> registro -> CMED
    def by_registro(self, code, text, measure, amount, volume):
        if code not in self.tuss.index:
            return None
        term = self.tuss.loc[code]
        key = term["chave"]
        own = substance_key(description_substance(text))
        if not key or not own or key.split()[0] not in own.split() + text.split():
            return None                                      # código próprio da Unimed na mesma faixa
        rows = self.cmed_by_registro.get(term["registro"])
        if rows is None:
            rows = self.cmed_by_key.get(key)                 # registro fora da lista de 2025: a substância
            if rows is None:
                return None
            target = doses(normalize(term["apresentacao"]))
            rows = rows[rows["doses"].map(lambda d: bool(target) and target <= d)]
            if rows.empty:
                return None
            source = "cmed_substancia_tuss"
        else:
            source = "cmed_registro"
        prices = [unit_price(r[self.price_column], r["apresentacao"], measure, amount, volume)
                  for _, r in rows.iterrows()]
        s = _summary(prices)
        if s is None:
            return None
        return source, f"{term['termo']} {term['apresentacao']}", s, 1.0

    # 2. descrição genérica -> substância + dose + via -> CMED
    def by_name(self, text, measure, amount, volume):
        key = substance_key(description_substance(text))
        rows = self.cmed_by_key.get(key)
        if rows is None:
            return None, "substancia_nao_achada_na_cmed"
        want = doses(re.sub(r"\(CADA.*\)|\b(TB|BG|FR|FRS|POTE|BISNAGA)\s+\d+(\.\d+)?\s*(G|ML|L)\b", "", text))
        if want:
            rows = rows[rows["doses"].map(lambda d: want <= d)]
            if rows.empty:
                return None, "dose_nao_achada_na_cmed"
        via = route(text)
        if via is not None:
            same = rows[rows["via"] == via]
            if same.empty:
                return None, "via_nao_achada_na_cmed"
            rows = same
        if volume is not None:                 # o frasco do mesmo volume, se a CMED tiver; senão, o preço do mL
            vols = rows["apresentacao"].map(lambda a: package(a)[1])
            if (vols == volume).any():
                rows = rows[vols == volume]
        prices = [unit_price(r[self.price_column], r["apresentacao"], measure, amount, volume)
                  for _, r in rows.iterrows()]
        s = _summary(prices)
        if s is None:
            return None, "embalagem_sem_volume"
        ref = f"{rows['substancia'].iloc[0]} {sorted(want) if want else ''} ({s[3]} apresentações)"
        return ("cmed_nome", ref, s, 1.0), None

    # 3. o resto -> CATMAT mais parecido no BPS
    def by_bps(self, queries):
        """queries: (descrição, medida, quantidade). Para cada uma, os candidatos do CATMAT com o mesmo item
        (1ª palavra), os mesmos números e medidas e uma unidade que converte para a medida da Unimed. Fica o
        melhor e os que estão a até BPS_BAND da pontuação dele; o preço é a mediana deles (uma compra
        registrada na unidade errada não decide sozinha). Devolve (candidatos, fatores, pontuação)."""
        vectorizer, matrix = self._bps_vectors()
        sims = (vectorizer.transform([q[0] for q in queries]) @ matrix.T).tocsr()
        out = []
        for i, (text, measure, amount) in enumerate(queries):
            start, end = sims.indptr[i], sims.indptr[i + 1]
            idx, data = sims.indices[start:end], sims.data[start:end]
            order = np.argsort(-data)[:200]
            item = re.split(r"[ ,:]", text)[0]
            wanted, wanted_specs = numbers(text), specs(text)
            chosen, factors, best = [], [], None
            for k in order:
                score = float(data[k])
                if best is not None and score < best - BPS_BAND:
                    break
                cand = self.bps.iloc[idx[k]]
                if cand["item"] != item or not wanted <= cand["numeros"] or not wanted_specs <= cand["medidas"]:
                    continue
                factor = bps_factor(measure, amount, cand["unidade"])
                if factor is None:
                    continue
                best = score if best is None else best
                chosen.append(idx[k])
                factors.append(factor)
            if best is None or best < MIN_BPS_SCORE:
                out.append(([], [], best or (float(data[order[0]]) if len(order) else 0.0)))
            else:
                out.append((chosen, factors, best))
        return out

    def _bps_prices(self, chosen, factors):
        """Os preços dos candidatos escolhidos no BPS, já na medida da Unimed (preço × fator)."""
        cands = self.bps.iloc[chosen]
        f = np.asarray(factors)
        top = cands.iloc[0]
        return {"fonte": "bps", "referencia": f"{top['descricao']} [{top['unidade']}]",
                "n_candidatos": int(cands["n"].sum()),
                "preco_unitario": float(np.median(cands["preco"].to_numpy() * f)),
                "preco_min": float((cands["preco_min"].to_numpy() * f).min()),
                "preco_max": float((cands["preco_max"].to_numpy() * f).max()),
                "mes_preco": cands["mes"].max(),
                "preco_tabela": float(np.median(cands["preco_base"].to_numpy() * f)),
                "motivo_sem_preco": None}

    def match(self, codes):
        """codes: DataFrame com cod_prod_med, procedimento, tipo, n_itens -> PRICE_COLUMNS."""
        rows, pending = [], []
        for c in codes.itertuples(index=False):
            text = normalize(c.procedimento)
            base = {"cod_prod_med": c.cod_prod_med, "procedimento": c.procedimento, "tipo": c.tipo,
                    "n_itens": int(c.n_itens)}
            if not text or text in ("NAO INFORMADO",):
                rows.append({**base, "motivo_sem_preco": "sem_descricao"})
                continue
            measure, amount = unit_measure(text)
            vol = VOLUME_RE.findall(re.sub(r"\(CADA.*?\)", "", text))
            volume = float(vol[-1][0]) * (1000 if vol[-1][1] == "L" else 1) if vol else None
            base["medida"] = f"{float(amount):g} {measure}"
            found, reason = None, None
            if c.tipo == "MEDICAMENTO":
                found = self.by_registro(str(c.cod_prod_med), text, measure, amount, volume)
                if found is None:
                    found, reason = self.by_name(text, measure, amount, volume)
            if found is not None:
                source, ref, (med, lo, hi, n), score = found
                rows.append({**base, "fonte": source, "referencia": ref, "n_candidatos": n,
                             "preco_unitario": med, "preco_min": lo, "preco_max": hi, "mes_preco": self.cmed["mes_preco"].iloc[0],
                             "preco_tabela": self.deflate(med, self.cmed["mes_preco"].iloc[0]), "pontuacao": score})
            else:
                rows.append({**base, "motivo_sem_preco": reason})
                pending.append((len(rows) - 1, text, measure, amount))
        if pending:
            log(f"BPS: {len(pending):,} codes")
            found = self.by_bps([(text, measure, amount) for _, text, measure, amount in pending])
            for (k, *_), (chosen, factors, score) in zip(pending, found):
                rows[k]["pontuacao"] = score
                if not chosen:
                    rows[k]["motivo_sem_preco"] = rows[k].get("motivo_sem_preco") or "sem_item_parecido_no_bps"
                    continue
                rows[k].update(self._bps_prices(chosen, factors))
        out = pd.DataFrame(rows).reindex(columns=PRICE_COLUMNS)
        return out.sort_values("n_itens", ascending=False, kind="stable").reset_index(drop=True)
