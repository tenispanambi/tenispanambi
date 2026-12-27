"""Lançamento oficial pela Central e resposta autenticada do adversário."""
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from django.utils import timezone
from .models import Jogo, Jogador, ParticipanteJogo, SetJogo, Notificacao, Torneio
from .central_models import CentralPartida, CentralRodada
from .central_quadras import liberar_e_reorganizar
from .services.ranking import recalcular_ranking


def ler_sets(post):
    sets=[]
    for i in range(1,4):
        a=(post.get(f"set{i}_a") or "").strip()
        b=(post.get(f"set{i}_b") or "").strip()
        if not a and not b:
            continue
        if len(sets)!=i-1 or not a.isascii() or not b.isascii() or not a.isdigit() or not b.isdigit() or len(a)>2 or len(b)>2:
            raise ValueError("Preencha os sets completos, em ordem.")
        a,b=int(a),int(b)
        maior,menor=max(a,b),min(a,b)
        if not ((maior==6 and menor<=4) or (maior==7 and menor in (5,6))):
            raise ValueError("Placar de set inválido. Use 6/0 a 6/4, 7/5 ou 7/6.")
        sets.append((a,b))
    if not sets:
        raise ValueError("Informe o placar.")
    v=[int(a>b) for a,b in sets]
    if len(v)>1 and (sum(v)==len(v)/2 or (len(v)==3 and v[0]==v[1])):
        raise ValueError("Informe um set único ou o resultado completo de melhor de três sets.")
    return sets


def logar(partida,tipo,usuario,**dados):
    eventos=list(partida.historico_resultados or [])
    eventos.append(dict(tipo=tipo,quando=timezone.now().isoformat(),usuario_id=usuario.pk,**dados))
    partida.historico_resultados=eventos


def avisar_pendencia(jogo, lancador):
    link=f"/resultado-pendente/{jogo.pk}/"
    Notificacao.objects.filter(link=link).delete()
    for p in jogo.participantes.filter(lado="B").select_related("jogador"):
        Notificacao.objects.create(jogador=p.jogador,titulo="🎾 Resultado do Championship",
            mensagem=f"{lancador.nome} informou o resultado no tablet.\n\n{jogo.descricao_confronto()}\nPlacar: {jogo.placar_resumido()}\nConfira e confirme ou conteste.",
            link=link)


def gravar_sets(jogo,sets):
    jogo.sets.all().delete()
    for i,(a,b) in enumerate(sets,1):
        SetJogo.objects.create(jogo=jogo,numero_set=i,games_lado_a=a,games_lado_b=b)
    vencedor=jogo.vencedor_lado()
    if vencedor is None:
        raise ValueError("Não há vencedor no placar.")
    jogo.participantes.update(vencedor=False,pontos_ranking=0)
    jogo.participantes.filter(lado=vencedor).update(vencedor=True)


def lancar(rodada, partida, operador, post, sair_ids=()):
    if not rodada.modo_oficial or partida.simulacao or partida.terminou_em or partida.jogo_id:
        raise ValueError("Essa partida não está disponível para lançamento.")
    atletas=list(partida.atletas.select_related("presenca","jogador"))
    if len(atletas)!=4 or len({a.jogador_id for a in atletas})!=4 or [a.lado for a in atletas].count("A")!=2 or [a.lado for a in atletas].count("B")!=2:
        raise ValueError("Sorteio inconsistente.")
    if not set(sair_ids).issubset({a.presenca_id for a in atletas}):
        raise ValueError("Jogadores de saída inválidos.")
    try:
        id_lancador=int(post.get("lancador",""))
    except (ValueError,TypeError):
        raise ValueError("Selecione quem informou o resultado.")
    lancador=next((a for a in atletas if a.jogador_id==id_lancador),None)
    if not lancador:
        raise ValueError("O lançador precisa participar da partida.")
    sets=ler_sets(post)
    # O sistema existente considera o lado A como o lançador e o B
    # como seus adversários. Mantemos a orientação no painel de quadra,
    # invertendo a representação oficial se o lançador estiver na dupla B.
    inverso=lancador.lado=="B"
    oficiais=[(b,a) for a,b in sets] if inverso else sets
    jogo=Jogo.objects.create(torneio=rodada.torneio,categoria=partida.categoria,
        tipo_jogo="CHAMPIONSHIP_DUPLAS",rodada=rodada.numero,fase=None,
        data_jogo=rodada.data,status="PENDENTE")
    for a in atletas:
        ParticipanteJogo.objects.create(jogo=jogo,jogador=a.jogador,lado="A" if a.lado==lancador.lado else "B")
    gravar_sets(jogo,oficiais)
    partida.jogo=jogo;partida.lancador=lancador.jogador;partida.lancado_em=timezone.now()
    logar(partida,"LANCADO",operador,lancador_id=id_lancador,placar=oficiais)
    partida.save(update_fields=["jogo","lancador","lancado_em","historico_resultados"])
    avisar_pendencia(jogo,lancador.jogador)
    liberar_e_reorganizar(rodada,partida,operador,sair_ids)
    return jogo


def reenviar(partida,operador,post):
    if not partida.rodada.modo_oficial or partida.simulacao or not partida.jogo_id or not partida.lancador_id:
        raise ValueError("Resultado indisponível.")
    jogo=Jogo.objects.select_for_update().get(pk=partida.jogo_id)
    if jogo.status!="CONTESTADO":
        raise ValueError("Somente resultados contestados podem ser reenviados.")
    sets=ler_sets(post)
    logar(partida,"REENVIADO",operador,placar_anterior=jogo.placar_resumido(),placar=sets)
    gravar_sets(jogo,sets)
    jogo.status="PENDENTE";jogo.save(update_fields=["status"])
    partida.respondido_por=None;partida.respondido_em=None
    partida.save(update_fields=["historico_resultados","respondido_por","respondido_em"])
    avisar_pendencia(jogo,partida.lancador)


def jogo_central(jogo_id):
    return CentralPartida.objects.filter(jogo_id=jogo_id).exists()


def resposta_central(request,jogo_id,acao):
    # Requisição GET antiga nunca confirma automaticamente.
    if request.method!="POST":
        return redirect("detalhe_notificacao_resultado",jogo_id=jogo_id)
    if acao not in ("confirmar","contestar"):
        raise PermissionDenied
    with transaction.atomic():
        referencia=get_object_or_404(CentralPartida.objects.select_related("rodada"),jogo_id=jogo_id)
        Torneio.objects.select_for_update().get(pk=referencia.rodada.torneio_id)
        partida=CentralPartida.objects.select_for_update().get(pk=referencia.pk)
        jogo=Jogo.objects.select_for_update().get(pk=jogo_id)
        jogador=Jogador.objects.filter(usuario=request.user).first()
        if not jogador or not jogo.participantes.filter(jogador=jogador,lado="B").exists():
            raise PermissionDenied("Somente um adversário autenticado pode responder.")
        if jogo.status!="PENDENTE":
            messages.info(request,"Resultado já respondido.")
            return redirect("meus_jogos")
        if acao=="confirmar":
            jogo.status="CONFIRMADO";jogo.save(update_fields=["status"])
            jogo.atualizar_participantes()
            # O id do jogo representa a ordem de conclusão por atleta: o
            # próximo confronto só é chamado após gravar o anterior.
            for p in jogo.participantes.all():
                anteriores=ParticipanteJogo.objects.filter(jogador_id=p.jogador_id,
                    jogo__torneio=jogo.torneio,jogo__categoria=jogo.categoria,jogo__rodada=jogo.rodada,
                    jogo__central_partida__isnull=False,jogo_id__lt=jogo.pk).values("jogo_id").distinct().count()
                if anteriores >= jogo.categoria.max_jogos_por_rodada:
                    p.pontos_ranking=0;p.save(update_fields=["pontos_ranking"])
            recalcular_ranking(jogo.torneio,jogo.categoria)
        else:
            jogo.status="CONTESTADO";jogo.save(update_fields=["status"])
        partida.respondido_por=jogador;partida.respondido_em=timezone.now()
        logar(partida,acao.upper(),request.user,jogador_id=jogador.pk,placar=jogo.placar_resumido())
        partida.save(update_fields=["respondido_por","respondido_em","historico_resultados"])
        Notificacao.objects.filter(link=f"/resultado-pendente/{jogo.pk}/").delete()
        for p in jogo.participantes.all():
            Notificacao.objects.create(jogador=p.jogador,titulo="✅ Resultado confirmado" if acao=="confirmar" else "Resultado contestado",
                mensagem=f"{jogador.nome} {('confirmou' if acao=='confirmar' else 'contestou')} o resultado.\n{jogo.descricao_confronto()}\n{jogo.placar_resumido()}")
    messages.success(request,"Resultado confirmado." if acao=="confirmar" else "Resultado contestado. A organização será informada no painel.")
    return redirect("meus_jogos")
