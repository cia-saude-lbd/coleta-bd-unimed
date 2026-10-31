"""Constrói as trajetórias em 3 etapas, uma partição por vez (1 mês ou 1 bucket):
  1. eventos      cada competência -> eventos por bucket em _staging/ (mês feito é pulado)
  2. consolidação por bucket: dedup entre competências, ordena, grava eventos/
  3. pacientes    resumo + dimensões + sentinela -> pacientes.parquet
  4. detalhes     todas as linhas/colunas de pessoa, endereco, drg, comorbidades -> detalhes/"""
import json
import shutil
from datetime import datetime

import pandas as pd

from .config.armazenamento import COLUNAS_RESUMO, LINHAS_POR_BLOCO, LayoutSaida
from .config.config import Config
from .construcao.eventos import (COLUNAS_FONTE, ConstrutorEventos, deduplicar_entre_competencias,
                                 resumo_por_paciente)
from .construcao.fonte import FonteParquet
from .construcao.pacientes import ConstrutorPacientes, gravar_detalhes
from .construcao.qualidade import RelatorioQualidade


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


class EtapaEventos:
    def __init__(self, cfg, fonte, layout):
        self.cfg, self.fonte, self.layout = cfg, fonte, layout

    def meses(self):
        """Inclui o ano seguinte ao fim do período (faturamento tardio)."""
        ini = self.cfg.data_inicio[:7]
        fim = f"{int(self.cfg.data_fim[:4]) + 1}-12"
        return [m for m in self.fonte.meses(self.cfg.view_eventos) if ini <= m <= fim]

    def executar(self, meses=None):
        meses = meses if meses is not None else self.meses()
        if not meses:
            raise RuntimeError(f"Nenhuma competência de '{self.cfg.view_eventos}' em "
                               f"{self.cfg.base_views} para o período configurado.")
        self.layout.dir_meses.mkdir(parents=True, exist_ok=True)
        for i, ym in enumerate(meses, 1):
            marcador = self.layout.marcador_mes(ym)
            if marcador.exists():
                continue
            rel = RelatorioQualidade()
            bruto = self.fonte.ler_mes(self.cfg.view_eventos, ym, COLUNAS_FONTE)
            ev = ConstrutorEventos(self.cfg, rel).construir(bruto, ym)
            del bruto
            for b, parte in ev.groupby(ev["id_pessoa"] % self.cfg.n_buckets):
                pasta = self.layout.staging_bucket(b)
                pasta.mkdir(parents=True, exist_ok=True)
                parte.to_parquet(pasta / f"{ym}.parquet", index=False)
            rel.salvar(marcador)
            log(f"eventos {ym} ({i}/{len(meses)}): {rel.contagens.get('eventos_gerados', 0):,}")


class EtapaConsolidacao:
    def __init__(self, cfg, layout):
        self.cfg, self.layout = cfg, layout

    def executar(self):
        rel = RelatorioQualidade()
        self.layout.dir_eventos.mkdir(parents=True, exist_ok=True)
        resumos = []
        for b in range(self.cfg.n_buckets):
            arqs = sorted(self.layout.staging_bucket(b).glob("*.parquet"))
            destino = self.layout.eventos_bucket(b)
            if not arqs:
                destino.unlink(missing_ok=True)
                continue
            ev = pd.concat([pd.read_parquet(a) for a in arqs], ignore_index=True)
            ev = deduplicar_entre_competencias(ev, rel)
            ev.to_parquet(destino, index=False, row_group_size=LINHAS_POR_BLOCO)
            resumos.append(resumo_por_paciente(ev))
        log(f"consolidado em {self.cfg.n_buckets} buckets")
        resumo = pd.concat(resumos, ignore_index=True) if resumos else pd.DataFrame(columns=COLUNAS_RESUMO)
        return resumo, rel


class EtapaPacientes:
    def __init__(self, cfg, fonte, layout):
        self.cfg, self.fonte, self.layout = cfg, fonte, layout

    def executar(self, resumo, rel):
        pac = ConstrutorPacientes(self.fonte, self.cfg, rel).montar(resumo)
        pac.to_parquet(self.layout.pacientes, index=False)
        log(f"pacientes: {len(pac):,}")
        return pac


class EtapaDetalhes:
    def __init__(self, cfg, fonte, layout):
        self.cfg, self.fonte, self.layout = cfg, fonte, layout

    def executar(self, rel):
        gravar_detalhes(self.fonte, self.layout, self.cfg.n_buckets, rel)
        log("detalhes das dimensões gravados")


class PipelineTrajetorias:
    def __init__(self, cfg=None):
        self.cfg = cfg or Config()
        self.fonte = FonteParquet(self.cfg.base_views)
        self.layout = LayoutSaida(self.cfg.saida)
        self.eventos = EtapaEventos(self.cfg, self.fonte, self.layout)
        self.consolidacao = EtapaConsolidacao(self.cfg, self.layout)
        self.pacientes = EtapaPacientes(self.cfg, self.fonte, self.layout)
        self.detalhes = EtapaDetalhes(self.cfg, self.fonte, self.layout)

    def _checar_regras(self, forcar):
        """Regras mudaram desde o último processamento? Só segue com forcar=True."""
        if not self.layout.regras.exists():
            return
        anterior = json.loads(self.layout.regras.read_text(encoding="utf-8"))["assinatura"]
        if anterior == self.cfg.assinatura():
            return
        if not forcar:
            raise RuntimeError(
                f"As regras mudaram (salvo: {anterior}, atual: {self.cfg.assinatura()}). "
                "Rode com forcar=True (CLI: --forcar) para reprocessar do zero.")
        shutil.rmtree(self.cfg.saida)

    def _relatorio_total(self, rel_consolidacao):
        rel = rel_consolidacao
        for m in sorted(self.layout.dir_meses.glob("*.json")):
            for k, v in RelatorioQualidade.carregar(m).contagens.items():
                rel.somar(k, v)
        return rel

    # contadores da etapa de eventos: refazer_pacientes os mantém do processamento salvo
    CONTADORES_EVENTOS = ("linhas_lidas", "dup_", "descartado_", "eventos_gerados")

    def refazer_pacientes(self):
        """Refaz só pacientes e detalhes a partir dos eventos já gravados, sem reler o requisitante.
        Para quando mudou o formato dessas tabelas, mas não as regras dos eventos (bem mais rápido
        que forcar=True)."""
        if not self.layout.manifesto.exists():
            raise RuntimeError(f"Não há processamento em {self.cfg.saida}: rode processar antes.")
        salvo = json.loads(self.layout.regras.read_text(encoding="utf-8"))
        atual = json.loads(json.dumps(self.cfg.regras_dict(), default=str))
        mudou = [k for k, v in atual.items() if k != "versao_formato" and salvo.get(k) != v]
        if mudou:
            raise RuntimeError(f"Mudaram regras dos eventos ({', '.join(mudou)}): rode com --forcar.")
        log(f"refazendo pacientes e detalhes em {self.cfg.saida} (eventos mantidos)")

        resumos = []
        for b in range(self.cfg.n_buckets):
            arq = self.layout.eventos_bucket(b)
            if arq.exists():
                ev = pd.read_parquet(arq, columns=["id_pessoa", "data", "valor_unitario", "oncologico", "rotulo"])
                resumos.append(resumo_por_paciente(ev))
                log(f"resumo dos eventos {b + 1}/{self.cfg.n_buckets}: {len(ev):,} eventos")
        resumo = pd.concat(resumos, ignore_index=True) if resumos else pd.DataFrame(columns=COLUNAS_RESUMO)
        rel = RelatorioQualidade()
        for k, v in RelatorioQualidade.carregar(self.layout.qualidade).contagens.items():
            if k.startswith(self.CONTADORES_EVENTOS):
                rel.somar(k, v)
        pac = self.pacientes.executar(resumo, rel)
        self.detalhes.executar(rel)
        rel.salvar(self.layout.qualidade)

        self.layout.regras.write_text(json.dumps(self.cfg.para_json(), indent=2, default=str),
                                      encoding="utf-8")
        manifesto = json.loads(self.layout.manifesto.read_text(encoding="utf-8"))
        manifesto.update(gerado_em=datetime.now().isoformat(timespec="seconds"), config=self.cfg.para_json(),
                         n_pacientes=int(len(pac)), grupos=pac["grupo"].value_counts().to_dict())
        self.layout.manifesto.write_text(json.dumps(manifesto, indent=2, ensure_ascii=False),
                                         encoding="utf-8")
        log("pronto")
        return manifesto

    def executar(self, forcar=False, meses=None, limpar_staging=False):
        """Roda as 4 etapas. Retomável: meses já processados são pulados.
        forcar=True apaga tudo e reprocessa. limpar_staging=True apaga _staging ao fim
        (economiza disco; o próximo run reprocessa todos os meses)."""
        if forcar and self.cfg.saida.exists():
            shutil.rmtree(self.cfg.saida)
        self._checar_regras(forcar)
        self.cfg.saida.mkdir(parents=True, exist_ok=True)
        self.layout.regras.write_text(json.dumps(self.cfg.para_json(), indent=2, default=str),
                                      encoding="utf-8")
        log(f"base: {self.cfg.base_views}")
        log(f"saída: {self.cfg.saida}")

        self.eventos.executar(meses)
        resumo, rel = self.consolidacao.executar()
        rel = self._relatorio_total(rel)
        pac = self.pacientes.executar(resumo, rel)
        self.detalhes.executar(rel)
        rel.salvar(self.layout.qualidade)

        manifesto = {
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "config": self.cfg.para_json(),
            "competencias": sorted(p.stem for p in self.layout.dir_meses.glob("*.json")),
            "n_pacientes": int(len(pac)),
            "n_eventos": int(rel.contagens.get("eventos_gerados", 0)
                             - rel.contagens.get("dup_entre_competencias", 0)),
            "grupos": pac["grupo"].value_counts().to_dict(),
        }
        self.layout.manifesto.write_text(json.dumps(manifesto, indent=2, ensure_ascii=False),
                                         encoding="utf-8")
        if limpar_staging:
            shutil.rmtree(self.layout.dir_staging, ignore_errors=True)
        log("pronto")
        return manifesto
