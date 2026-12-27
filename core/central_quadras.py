"""Despacho das duas quadras. Etapa 3: simulações e rodadas oficiais separadas."""
from collections import defaultdict
from itertools import combinations
from random import SystemRandom
from django.conf import settings
from django.db import connection
from django.db.models import Q, F
from django.utils import timezone
from .models import Jogo
from .central_models import CentralPartida, CentralPartidaAtleta, CentralMovimento

rng = SystemRandom()


def simulacao_permitida():
    return settings.DEBUG and connection.vendor == "sqlite"


def par(a, b):
    return tuple(sorted((a.jogador_id, b.jogador_id)))


def opcoes_duplas(grupo, usados):
    a, b, c, d = grupo
    possibilidades = [((a,b),(c,d)), ((a,c),(b,d)), ((a,d),(b,c))]
    return [duplas for duplas in possibilidades
            if all(par(*dupla) not in usados for dupla in duplas)]


def parceiros_usados(rodada):
    usados = set()
    for partida in rodada.partidas.prefetch_related("atletas"):
        lados = defaultdict(list)
        for atleta in partida.atletas.all():
            lados[atleta.lado].append(atleta.jogador_id)
        for ids in lados.values():
            if len(ids) == 2:
                usados.add(tuple(sorted(ids)))
    # Considera também jogos lançados pelo formulário oficial na mesma rodada.
    jogos = Jogo.objects.filter(torneio=rodada.torneio, rodada=rodada.numero,
        tipo_jogo="CHAMPIONSHIP_DUPLAS", status__in=["CONFIRMADO","PENDENTE","CONTESTADO"]
        ).filter(Q(fase__isnull=True)|Q(fase="")).prefetch_related("participantes")
    for jogo in jogos:
        lados = defaultdict(list)
        for p in jogo.participantes.all():
            lados[p.lado].append(p.jogador_id)
        for ids in lados.values():
            if len(ids) == 2:
                usados.add(tuple(sorted(ids)))
    return usados


def fila_disponivel(rodada):
    ocupados = CentralPartidaAtleta.objects.filter(em_quadra=True).values("jogador_id")
    return list(rodada.presencas.filter(saiu_em__isnull=True, inscricao__ativo=True,
        inscricao__categoria_id=F("categoria_id"), inscricao__jogador_id=F("jogador_id"), inscricao__torneio_id=rodada.torneio_id).exclude(jogador_id__in=ocupados
        ).select_related("categoria","jogador").order_by("ordem_fila","pk"))


def primeiro_grupo(fila, usados, preferencia=None):
    """Primeiro quarteto viável, minimalizando a ordem do último a chegar."""
    por_cat = defaultdict(list)
    for p in sorted(fila, key=lambda x:(x.ordem_fila,x.pk)):
        por_cat[p.categoria_id].append(p)
    candidatos = []
    for itens in por_cat.values():
        for i in range(3, len(itens)):
            achado = False
            for anteriores in combinations(itens[:i],3):
                grupo = (*anteriores,itens[i])
                validas = opcoes_duplas(grupo, usados)
                if validas:
                    candidatos.append((grupo, validas, grupo[-1].ordem_fila))
                    achado = True
                    break
            if achado:
                break
    if preferencia:
        ids, prioridade = preferencia
        grupo = tuple(p for p in sorted(fila,key=lambda x:x.ordem_fila) if p.pk in ids)
        if len(grupo)==4 and len({p.categoria_id for p in grupo})==1:
            validas = opcoes_duplas(grupo,usados)
            if validas:
                candidatos.append((grupo,validas,prioridade))
    if not candidatos:
        return None
    grupo, validas, _ = min(candidatos, key=lambda x: (x[2], tuple(p.ordem_fila for p in x[0])))
    return grupo, rng.choice(validas)


def pode_chamar(rodada):
    if not rodada.modo_oficial:
        return simulacao_permitida()
    t = rodada.torneio
    hoje = timezone.localdate()
    return (t.ativo and t.status in ("ABERTO","EM_ANDAMENTO") and t.controle_lancamento != "MANUAL"
            and rodada.data == hoje and (not t.data_inicio or hoje >= t.data_inicio)
            and (not t.data_fim or hoje <= t.data_fim)
            and (t.controle_lancamento not in ("SABADO","SÁBADO") or hoje.weekday()==5))


def despachar(rodada, operador, preferencia=None):
    """Chamado dentro da transação que bloqueia torneio e rodada."""
    if not pode_chamar(rodada) or not rodada.despacho_ativo:
        return 0
    usados = parceiros_usados(rodada)
    chamadas = 0
    for quadra in (1,2):
        if CentralPartida.objects.filter(quadra=quadra, terminou_em__isnull=True).exists():
            continue
        resultado = primeiro_grupo(fila_disponivel(rodada), usados, preferencia)
        if not resultado:
            break
        grupo, duplas = resultado
        agora = timezone.now()
        partida = CentralPartida.objects.create(rodada=rodada, categoria=grupo[0].categoria,
            quadra=quadra, iniciou_em=agora, operador=operador, simulacao=not rodada.modo_oficial)
        for lado, dupla in zip("AB", duplas):
            usados.add(par(*dupla))
            for p in dupla:
                CentralPartidaAtleta.objects.create(partida=partida, presenca=p, jogador=p.jogador,
                    lado=lado, ordem_anterior=p.ordem_fila, em_quadra=True)
                CentralMovimento.objects.create(rodada=rodada,presenca=p,tipo="CHAMADA",
                    ordem=p.ordem_fila,quando=agora,operador=operador)
        chamadas += 1
    return chamadas


def ordem_retorno(esperando, retornando, usados):
    """Sorteia quem completa o próximo grupo; demais mantêm ordem relativa."""
    retornando = list(retornando)
    resto = len(esperando) % 4
    if not resto:
        return retornando
    parcial = esperando[-resto:]
    n = 4 - resto
    validas = [sub for sub in combinations(retornando,n)
                if opcoes_duplas((*parcial,*sub),usados)]
    if not validas:
        return retornando
    escolhidos = rng.choice(validas)
    ids = {p.pk for p in escolhidos}
    return list(escolhidos) + [p for p in retornando if p.pk not in ids]


def finalizar_simulacao(rodada, partida, operador, sair_ids=()):
    if rodada.modo_oficial or not simulacao_permitida() or not partida.simulacao:
        raise ValueError("Finalização de teste indisponível.")
    liberar_e_reorganizar(rodada,partida,operador,sair_ids)


def liberar_e_reorganizar(rodada, partida, operador, sair_ids=()):
    if partida.terminou_em or partida.rodada_id != rodada.pk:
        raise ValueError("Partida indisponível.")
    if rodada.modo_oficial and (partida.simulacao or not partida.jogo_id):
        raise ValueError("A partida oficial precisa de um resultado registrado.")
    if not rodada.modo_oficial and not partida.simulacao:
        raise ValueError("Modo de partida incompatível.")
    atletas = list(partida.atletas.select_related("presenca__categoria","presenca__jogador"
                   ).order_by("ordem_anterior","pk"))
    ids = {a.presenca_id for a in atletas}
    if len(atletas) != 4 or not set(sair_ids).issubset(ids):
        raise ValueError("Participantes inválidos.")
    # Captura os que aguardavam antes de devolver os quatro.
    esperando = [p for p in fila_disponivel(rodada) if p.categoria_id==partida.categoria_id]
    retornam = [a.presenca for a in atletas if a.presenca_id not in sair_ids]
    agora = timezone.now()
    partida.terminou_em=agora
    partida.finalizada_por=operador
    partida.save(update_fields=["terminou_em","finalizada_por"])
    partida.atletas.update(em_quadra=False)
    for a in atletas:
        p=a.presenca
        if p.pk in sair_ids:
            p.saiu_em=agora;p.saiu_por=operador;p.motivo_saida="CHECKOUT"
            p.save(update_fields=["saiu_em","saiu_por","motivo_saida"])
            CentralMovimento.objects.create(rodada=rodada,presenca=p,tipo="CHECKOUT",quando=agora,ordem=p.ordem_fila,operador=operador)
    usados=parceiros_usados(rodada)
    retorno=ordem_retorno(esperando,retornam,usados)
    preferencia=None
    if 0 < len(esperando) < 4:
        grupo=(*esperando,*retorno[:4-len(esperando)])
        if len(grupo)==4 and opcoes_duplas(grupo,usados):
            # Grupo antigo que já esperava, completado por sorteio no fim
            # da partida. Não perde a vez para uma fila mais recente.
            preferencia=({p.pk for p in grupo},esperando[-1].ordem_fila)
    for p in retorno:
        rodada.ultima_ordem += 1
        p.ordem_fila=rodada.ultima_ordem;p.fila_desde=agora
        p.save(update_fields=["ordem_fila","fila_desde"])
        CentralMovimento.objects.create(rodada=rodada,presenca=p,tipo="RETORNO",quando=agora,ordem=p.ordem_fila,operador=operador)
    rodada.save(update_fields=["ultima_ordem"])
    despachar(rodada,operador,preferencia)
