"""Painel público somente leitura: nenhuma operação de fila/ranking."""
from collections import defaultdict
from django.http import JsonResponse, Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from .central_models import CentralRodada, CentralPartida
from .central_quadras import fila_disponivel, parceiros_usados, pode_chamar
from .central_views import campeonatos
from .central_previsao import jogos_concluidos, marcar_jogos, duracao_partida, prever_chamadas
from .models import Jogo, InscricaoTorneio
from django.db.models import Q


def atleta(j):
    try:
        foto = j.foto.url if j.foto else ""
    except (AttributeError, ValueError):
        foto = ""
    return {"id": j.pk, "nome": j.nome, "foto": foto}


def iso(valor):
    return valor.isoformat() if valor else None


def times(participantes):
    return [[atleta(p.jogador) for p in participantes if p.lado == lado] for lado in ("A", "B")]


def atleta_rodada(p, contagem, limite):
    marcar_jogos(p, contagem, limite)
    return {**atleta(p.jogador), "jogos": p.jogos_rodada,
            "limite_atingido": p.limite_atingido}


def partida_publica(p, contagem):
    participantes = list(p.atletas.all())
    return {"id": p.pk, "quadra": p.quadra, "categoria": p.categoria.categoria,
            "inicio": iso(p.iniciou_em), "duplas": [
                [atleta_rodada(a, contagem, p.categoria.max_jogos_por_rodada)
                 for a in participantes if a.lado == lado] for lado in ("A", "B")]}


def resultado_publico(p):
    j = p.jogo
    # Resultado oficial pode inverter os lados do sorteio para a aprovação.
    participantes = list(j.participantes.all())
    status = j.status
    sets = sorted(j.sets.all(), key=lambda s: (s.numero_set, s.pk))
    vencedor = next((x.lado for x in participantes if x.vencedor), None)
    return {"id": p.pk, "quadra": p.quadra, "categoria": p.categoria.categoria,
            "fim": iso(p.terminou_em), "duracao": duracao_partida(p), "duplas": times(participantes),
            "status": status, "vencedor": vencedor if status == "CONFIRMADO" else None,
            "placar": [[s.games_lado_a, s.games_lado_b] for s in sets] if status != "CONTESTADO" else []}


def destaques(rodada):
    """Pontuação da rodada: replica o limite e a ordem do ranking oficial."""
    inscritos = set(InscricaoTorneio.objects.filter(torneio_id=rodada.torneio_id, ativo=True)
                    .values_list("categoria_id", "jogador_id"))
    jogos = (Jogo.objects.filter(torneio_id=rodada.torneio_id, rodada=rodada.numero,
                tipo_jogo="CHAMPIONSHIP_DUPLAS")
             .filter(Q(fase__isnull=True) | Q(fase=""))
             .filter(Q(status="CONFIRMADO") | Q(central_partida__isnull=False))
             .select_related("categoria").prefetch_related("participantes__jogador", "sets").order_by("id"))
    vagas = defaultdict(int)
    pontos = {}
    for j in jogos:
        if not j.categoria_id or j.categoria.categoria not in ("A", "B", "C"):
            continue
        limite = j.categoria.max_jogos_por_rodada
        feitos = {"A": sum(s.games_lado_a for s in j.sets.all()),
                  "B": sum(s.games_lado_b for s in j.sets.all())}
        vistos = set()
        for p in j.participantes.all():
            k = (j.categoria_id, p.jogador_id)
            if k in vistos or k not in inscritos or vagas[k] >= limite:
                continue
            vistos.add(k)
            vagas[k] += 1
            if j.status != "CONFIRMADO" or p.lado not in feitos:
                continue
            item = pontos.setdefault(k, {**atleta(p.jogador), "categoria": j.categoria.categoria,
                                         "pontos": 0, "vitorias": 0, "jogos": 0})
            item["pontos"] += (20 if p.vencedor else 5) + feitos[p.lado]
            item["vitorias"] += int(p.vencedor)
            item["jogos"] += 1
    return {cat: sorted((p for p in pontos.values() if p["categoria"] == cat),
                        key=lambda p: (-p["pontos"], -p["vitorias"], p["nome"].casefold(), p["id"]))[:3]
            for cat in ("A", "B", "C")}


@never_cache
@require_safe
def ao_vivo(request):
    return render(request, "central/ao_vivo.html")


@never_cache
@require_safe
def ao_vivo_dados(request):
    torneios = campeonatos().order_by("-ano", "-edicao", "-pk")
    escolhido = request.GET.get("torneio")
    if escolhido:
        if not escolhido.isascii() or not escolhido.isdecimal() or len(escolhido) > 10 or not 0 < int(escolhido) <= 2147483647:
            raise Http404
        torneio = torneios.filter(pk=int(escolhido)).first()
        if not torneio:
            raise Http404
    else:
        # Se houver mais de um ativo, prioriza aquele com rodada oficial aberta.
        torneio = torneios.filter(rodadas_central__modo_oficial=True,
                                   rodadas_central__fechou_em__isnull=True).first() or torneios.first()
    dados = {"agora": iso(timezone.now()), "torneio": None, "rodada": None, "quadras": [],
             "filas": {c: [] for c in "ABC"}, "proximos": [], "resultados": [],
             "destaques": {c: [] for c in "ABC"}, "presentes": 0, "finalizadas": 0}
    if torneio:
        dados["torneio"] = {"id": torneio.pk, "nome": torneio.nome, "total": torneio.total_rodadas,
                            "inicio": torneio.data_inicio.isoformat() if torneio.data_inicio else None}
        qs = CentralRodada.objects.filter(torneio=torneio, modo_oficial=True)
        rodada = qs.filter(fechou_em__isnull=True).first() or qs.order_by("-numero").first()
        if rodada:
            aberta = rodada.fechou_em is None
            dados["rodada"] = {"id": rodada.pk, "numero": rodada.numero, "aberta": aberta,
                               "despacho": bool(aberta and rodada.despacho_ativo and pode_chamar(rodada))}
            partidas = rodada.partidas.filter(simulacao=False).select_related("categoria")
            if aberta:
                em_jogo = list(partidas.filter(terminou_em__isnull=True)
                               .prefetch_related("atletas__jogador", "atletas__presenca").order_by("quadra"))
                contagem = jogos_concluidos(rodada)
                dados["quadras"] = [partida_publica(p, contagem) for p in em_jogo]
                fila = fila_disponivel(rodada)
                for p in fila:
                    if p.categoria.categoria in dados["filas"]:
                        dados["filas"][p.categoria.categoria].append(
                            atleta_rodada(p, contagem, p.categoria.max_jogos_por_rodada))
                if fila:
                    dados["proximos"] = [{"categoria": g["letra"], "tipo": g["tipo"],
                        "faltam": g["faltam"], "quadras": g["quadras"], "ordem_pronto": g["ordem_pronto"],
                        "atletas": [atleta(p.jogador) for p in g["jogadores"]]}
                         for g in prever_chamadas(fila, em_jogo, parceiros_usados(rodada))]
                dados["presentes"] = rodada.presencas.filter(saiu_em__isnull=True).count()
            finalizadas = partidas.filter(terminou_em__isnull=False, jogo__isnull=False)
            dados["finalizadas"] = finalizadas.count()
            dados["resultados"] = [resultado_publico(p) for p in finalizadas.select_related("jogo")
                .prefetch_related("jogo__participantes__jogador", "jogo__sets").order_by("-terminou_em", "-pk")[:8]]
            dados["destaques"] = destaques(rodada)
    return JsonResponse(dados, json_dumps_params={"ensure_ascii": False})
