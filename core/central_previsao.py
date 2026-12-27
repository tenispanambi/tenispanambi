"""Informações de leitura sobre a fila e partidas, sem despachar ou sortear."""
from collections import defaultdict
from itertools import combinations
from django.db.models import Count
from .central_models import CentralPartidaAtleta
from .central_quadras import opcoes_duplas


def jogos_concluidos(rodada):
    """Conta partidas encerradas, inclusive pendentes, independentemente do check-in."""
    linhas = (CentralPartidaAtleta.objects.filter(partida__rodada=rodada,
                                                 partida__terminou_em__isnull=False,
                                                 partida__simulacao=not rodada.modo_oficial)
              .values("jogador_id").annotate(total=Count("partida_id", distinct=True)))
    return {x["jogador_id"]: x["total"] for x in linhas}


def marcar_jogos(obj, contagem, limite):
    obj.jogos_rodada = contagem.get(obj.jogador_id, 0)
    obj.limite_atingido = limite > 0 and obj.jogos_rodada >= limite


def duracao_partida(partida):
    if not partida.terminou_em or not partida.iniciou_em:
        return "—"
    secs = max(0, int((partida.terminou_em - partida.iniciou_em).total_seconds()))
    h, resto = divmod(secs, 3600)
    m, s = divmod(resto, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def primeiro_viavel(itens, usados):
    # A mesma ordem e o mesmo critério de primeiro_grupo, mas sem consumir sorteio.
    for i in range(3, len(itens)):
        for anteriores in combinations(itens[:i], 3):
            grupo = (*anteriores, itens[i])
            if opcoes_duplas(grupo, usados):
                return grupo
    return None


def prever_chamadas(fila, partidas, usados):
    """Projeção de grupos completos e prioridade condicional de uma fila parcial.

    Não reserva quadra nem escolhe os retornantes. A condição pode desaparecer
    por check-out, novas chegadas ou alteração de parcerias antes da liberação.
    """
    por_cat = defaultdict(list)
    for p in sorted(fila, key=lambda x: (x.ordem_fila, x.pk)):
        por_cat[p.categoria_id].append(p)

    saida = []
    for cat_id, itens in por_cat.items():
        restantes = list(itens)
        while len(restantes) >= 4:
            grupo = primeiro_viavel(restantes, usados)
            if grupo is None:
                break
            saida.append({"tipo": "pronto", "letra": grupo[0].categoria.categoria,
                          "jogadores": grupo, "prioridade": grupo[-1].ordem_fila,
                          "faltam": 0, "quadras": []})
            ids = {p.pk for p in grupo}
            restantes = [p for p in restantes if p.pk not in ids]

        # A preferência real só existe quando a fila dessa categoria tem 1 a 3 atletas.
        if not 0 < len(itens) < 4:
            continue
        faltam = 4 - len(itens)
        quadras = []
        for partida in partidas:
            if partida.categoria_id != cat_id or partida.terminou_em:
                continue
            retornantes = [a.presenca for a in partida.atletas.all()
                           if a.em_quadra and not a.presenca.saiu_em and a.presenca.categoria_id == cat_id]
            if any(opcoes_duplas((*itens, *sub), usados) for sub in combinations(retornantes, faltam)):
                quadras.append(partida.quadra)
        if quadras:
            saida.append({"tipo": "condicional", "letra": itens[0].categoria.categoria,
                          "jogadores": tuple(itens), "prioridade": itens[-1].ordem_fila,
                          "faltam": faltam, "quadras": sorted(set(quadras))})
    saida.sort(key=lambda g: (g["prioridade"], tuple(p.ordem_fila for p in g["jogadores"])))
    n = 0
    for g in saida:
        if g["tipo"] == "pronto":
            n += 1
            g["ordem_pronto"] = n
        else:
            g["ordem_pronto"] = None
    return saida
