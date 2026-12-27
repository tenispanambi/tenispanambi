"""Confirmação administrativa da Central, separada da aprovação do adversário."""
from collections import defaultdict
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import Jogo, Torneio, InscricaoTorneio, Notificacao
from .central_models import CentralPartida
from .central_resultados import logar, ler_sets
from .services.ranking import recalcular_ranking


def central_vinculado(obj):
    return bool(obj and obj.pk and CentralPartida.objects.filter(jogo_id=obj.pk).exists())


def validar_vinculo(partida, jogo):
    r = partida.rodada
    cat = partida.categoria
    if partida.simulacao or not r.modo_oficial or not partida.terminou_em or cat.torneio_id != r.torneio_id:
        raise ValueError("A partida não é uma partida oficial encerrada com categoria válida.")
    if (jogo.torneio_id not in (None, r.torneio_id) or jogo.categoria_id not in (None, cat.pk)
            or jogo.rodada not in (None, r.numero) or jogo.fase not in (None, "")
            or jogo.tipo_jogo != "CHAMPIONSHIP_DUPLAS" or jogo.data_jogo != r.data):
        raise ValueError("Dados do jogo conflitam com a Central; revise antes de prosseguir.")
    atletas = list(partida.atletas.all())
    participantes = list(jogo.participantes.all())
    if len(atletas) != 4 or len(participantes) != 4 or len({a.jogador_id for a in atletas}) != 4:
        raise ValueError("Partida sem quatro participantes válidos.")
    lancador = next((a for a in atletas if a.jogador_id == partida.lancador_id), None)
    if not lancador:
        raise ValueError("Lançador não identificado.")
    esperado = {(a.jogador_id, "A" if a.lado == lancador.lado else "B") for a in atletas}
    if len([a for a in atletas if a.lado == "A"]) != 2 or len([a for a in atletas if a.lado == "B"]) != 2:
        raise ValueError("Sorteio inconsistente.")
    if esperado != {(p.jogador_id, p.lado) for p in participantes}:
        raise ValueError("Participantes ou duplas divergem do sorteio original.")
    sets = list(jogo.sets.order_by("numero_set", "pk"))
    if not 1 <= len(sets) <= 3 or [s.numero_set for s in sets] != list(range(1, len(sets)+1)):
        raise ValueError("Placar incompleto ou fora de ordem.")
    dados = {}
    for s in sets:
        dados[f"set{s.numero_set}_a"] = str(s.games_lado_a)
        dados[f"set{s.numero_set}_b"] = str(s.games_lado_b)
    ler_sets(dados)
    return cat


def ajustar_pontos_central(rodada, categoria):
    """Replica a reserva de vagas do ranking: pendente/contestado também ocupa vaga."""
    inscritos = set(InscricaoTorneio.objects.filter(torneio_id=rodada.torneio_id,
                     categoria=categoria, ativo=True).values_list("jogador_id", flat=True))
    jogos = (Jogo.objects.filter(torneio_id=rodada.torneio_id, categoria=categoria,
                                 rodada=rodada.numero, tipo_jogo="CHAMPIONSHIP_DUPLAS")
             .filter(Q(fase__isnull=True)|Q(fase=""))
             .filter(Q(status="CONFIRMADO")|Q(central_partida__isnull=False))
             .prefetch_related("participantes", "sets").order_by("id"))
    contagem = defaultdict(int)
    for j in jogos:
        central = CentralPartida.objects.filter(jogo_id=j.pk).exists()
        feitos = {"A":sum(s.games_lado_a for s in j.sets.all()),
                  "B":sum(s.games_lado_b for s in j.sets.all())}
        vistos = set()
        for p in j.participantes.all():
            if p.jogador_id in vistos:
                continue
            vistos.add(p.jogador_id)
            vale = p.jogador_id in inscritos and contagem[p.jogador_id] < categoria.max_jogos_por_rodada
            if p.jogador_id in inscritos:
                contagem[p.jogador_id] += 1
            if not central:
                continue
            pontos = ((20 if p.vencedor else 5) + feitos[p.lado]
                      if vale and j.status == "CONFIRMADO" and p.lado in feitos else 0)
            if p.pontos_ranking != pontos:
                p.pontos_ranking = pontos
                p.save(update_fields=["pontos_ranking"])


@transaction.atomic
def operacao_admin(jogo_id, usuario, acao):
    if not usuario.is_active or not usuario.is_superuser:
        raise ValueError("Apenas superusuários podem executar esta operação.")
    referencia = CentralPartida.objects.filter(jogo_id=jogo_id).select_related("rodada").first()
    if not referencia:
        raise ValueError("O jogo não foi criado pela Central.")
    Torneio.objects.select_for_update().get(pk=referencia.rodada.torneio_id)
    partida = CentralPartida.objects.select_for_update().get(pk=referencia.pk)
    jogo = Jogo.objects.select_for_update().get(pk=jogo_id)
    cat = validar_vinculo(partida, jogo)
    if acao == "confirmar":
        if jogo.status != "PENDENTE":
            raise ValueError("Somente resultados pendentes podem ser confirmados por esta ação.")
    elif acao == "reparar":
        if jogo.status != "CONFIRMADO":
            raise ValueError("A reparação de vínculo destina-se a jogos confirmados.")
        if jogo.torneio_id is not None and jogo.categoria_id is not None and jogo.rodada is not None:
            raise ValueError("O vínculo já está completo; não há campos ausentes a reparar.")
    else:
        raise ValueError("Operação desconhecida.")

    # Completa exclusivamente campos ausentes, com metadados do sorteio persistido.
    anterior = {"torneio": jogo.torneio_id, "categoria": jogo.categoria_id, "rodada": jogo.rodada}
    jogo.torneio_id = partida.rodada.torneio_id
    jogo.categoria_id = cat.pk
    jogo.rodada = partida.rodada.numero
    if acao == "confirmar":
        jogo.status = "CONFIRMADO"
    jogo.save(update_fields=["torneio", "categoria", "rodada", "status"])
    jogo.atualizar_participantes()
    ajustar_pontos_central(partida.rodada, cat)
    recalcular_ranking(partida.rodada.torneio, cat)
    if acao == "confirmar":
        # Não atribui a aprovação a um adversário. O usuário administrativo fica no log.
        partida.respondido_por = None
        partida.respondido_em = timezone.now()
        logar(partida, "CONFIRMADO_ADMIN", usuario, vinculo_anterior=anterior,
              placar=jogo.placar_resumido())
        partida.save(update_fields=["respondido_por", "respondido_em", "historico_resultados"])
        Notificacao.objects.filter(link=f"/resultado-pendente/{jogo.pk}/").delete()
        for p in jogo.participantes.all():
            Notificacao.objects.create(jogador=p.jogador, titulo="Resultado confirmado pela organização",
                mensagem=f"O resultado foi confirmado administrativamente.\n{jogo.descricao_confronto()}\n{jogo.placar_resumido()}")
    else:
        logar(partida, "VINCULO_REPARADO_ADMIN", usuario, vinculo_anterior=anterior)
        partida.save(update_fields=["historico_resultados"])
