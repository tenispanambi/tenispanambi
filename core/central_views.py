from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction, IntegrityError
from django.http import Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from .models import Torneio, InscricaoTorneio, Jogo
from .central_models import CentralRodada, CentralPresenca, CentralMovimento, CentralPartida, CentralPartidaAtleta
from .central_quadras import simulacao_permitida, despachar, finalizar_simulacao, fila_disponivel, pode_chamar
from .central_resultados import lancar as lancar_oficial, reenviar
from .central_fila import organizar_fila
from .central_quadras import parceiros_usados
from .central_previsao import jogos_concluidos, marcar_jogos, duracao_partida, prever_chamadas

GRUPO = "Central Championship"


def permitido(user):
    return user.is_active and (user.is_superuser or user.groups.filter(name=GRUPO).exists())


def campeonatos():
    return Torneio.objects.filter(ativo=True, tipo="RANKING", disputa="DUPLAS",
                                  nome__icontains="championship", status__in=["ABERTO", "EM_ANDAMENTO"])


class RegraCentral(ValueError):
    pass


def inteiro(valor):
    try:
        n = int(valor)
        if not 1 <= n <= 2147483647:
            raise ValueError
        return n
    except (ValueError, TypeError, OverflowError):
        raise RegraCentral("Identificador inválido.")


def link_painel(torneio_id):
    return reverse("central_painel") + f"?torneio={torneio_id}"


@transaction.atomic
def agir(request, torneio_id):
    torneio = get_object_or_404(campeonatos().select_for_update(), pk=torneio_id)
    acao = request.POST.get("acao")
    rodada = CentralRodada.objects.select_for_update().filter(torneio=torneio, fechou_em__isnull=True).first()
    agora = timezone.now()
    if acao == "abrir":
        if rodada:
            raise RegraCentral("Já existe uma rodada aberta.")
        numero = inteiro(request.POST.get("numero"))
        total = getattr(torneio, "total_rodadas", 0)
        if not total or numero > total:
            raise RegraCentral("Informe uma rodada dentro do total previsto no torneio.")
        modo_oficial = request.POST.get("modo") == "oficial"
        if not modo_oficial and not simulacao_permitida():
            raise RegraCentral("Simulação disponível apenas no ambiente local.")
        if modo_oficial:
            hoje=timezone.localdate()
            if torneio.controle_lancamento=="MANUAL" or (torneio.data_inicio and hoje<torneio.data_inicio) or (torneio.data_fim and hoje>torneio.data_fim) or (torneio.controle_lancamento in ("SABADO","SÁBADO") and hoje.weekday()!=5):
                raise RegraCentral("Esta data não está liberada para o campeonato oficial.")
            if Jogo.objects.filter(torneio=torneio,rodada=numero,tipo_jogo="CHAMPIONSHIP_DUPLAS").exists():
                raise RegraCentral("Já existem jogos oficiais nessa rodada. Não misture lançamentos manuais com a Central.")
        if CentralRodada.objects.filter(torneio=torneio, numero=numero,modo_oficial=modo_oficial).exists():
            raise RegraCentral("Essa rodada já foi registrada. Não é possível reutilizar seu número.")
        if not InscricaoTorneio.objects.filter(torneio=torneio, categoria__torneio=torneio, ativo=True).exists():
            raise RegraCentral("Cadastre as inscrições nas categorias antes de abrir a rodada.")
        CentralRodada.objects.create(torneio=torneio, numero=numero, aberta_por=request.user, modo_oficial=modo_oficial)
        return "Rodada aberta. A fila está disponível."
    if acao=="reenviar":
        partida=get_object_or_404(CentralPartida.objects.select_for_update(),pk=inteiro(request.POST.get("partida")),
            rodada__torneio=torneio,simulacao=False,jogo__status="CONTESTADO")
        try:
            reenviar(partida,request.user,request.POST)
        except ValueError as exc:
            raise RegraCentral(str(exc))
        return "Resultado corrigido e reenviado aos adversários."
    if not rodada or inteiro(request.POST.get("rodada")) != rodada.pk:
        raise RegraCentral("A rodada mudou. Atualize o painel.")
    if acao=="lancar_oficial":
        partida=get_object_or_404(CentralPartida.objects.select_for_update(),pk=inteiro(request.POST.get("partida")),rodada=rodada,terminou_em__isnull=True,simulacao=False)
        try:
            lancar_oficial(rodada,partida,request.user,request.POST,[inteiro(x) for x in request.POST.getlist("sair")])
        except ValueError as exc:
            raise RegraCentral(str(exc))
        return "Placar registrado, quadra liberada. Aguardando confirmação dos adversários."
    if acao in ("ativar_simulacao", "pausar_simulacao", "fim_simulado"):
        if acao == "ativar_simulacao":
            if not pode_chamar(rodada):
                raise RegraCentral("Chamadas não autorizadas para esta rodada/data.")
            if CentralRodada.objects.filter(despacho_ativo=True, fechou_em__isnull=True).exclude(pk=rodada.pk).exists() or CentralPartida.objects.filter(terminou_em__isnull=True).exclude(rodada=rodada).exists():
                raise RegraCentral("Já existe outra rodada usando as quadras.")
            rodada.despacho_ativo=True
            rodada.save(update_fields=["despacho_ativo"])
            despachar(rodada,request.user)
            return "Despacho automático ativado."
        if acao == "pausar_simulacao":
            rodada.despacho_ativo=False
            rodada.save(update_fields=["despacho_ativo"])
            return "Novas chamadas pausadas. Finalize os jogos em andamento."
        if rodada.modo_oficial or not simulacao_permitida():
            raise RegraCentral("Simulação indisponível.")
        partida=get_object_or_404(CentralPartida.objects.select_for_update(),pk=inteiro(request.POST.get("partida")),rodada=rodada,terminou_em__isnull=True,simulacao=True)
        try:
            finalizar_simulacao(rodada,partida,request.user,[inteiro(x) for x in request.POST.getlist("sair")])
        except ValueError as exc:
            raise RegraCentral(str(exc))
        return "Teste encerrado. Quadra liberada e fila atualizada; nenhum resultado oficial foi lançado."
    if acao == "checkin":
        inscricao = get_object_or_404(InscricaoTorneio.objects.select_related("jogador", "categoria"),
            pk=inteiro(request.POST.get("inscricao")), torneio=torneio, categoria__torneio=torneio,
            categoria__categoria__in=["A", "B", "C"], ativo=True)
        if InscricaoTorneio.objects.filter(torneio=torneio, jogador=inscricao.jogador, ativo=True).count() != 1:
            raise RegraCentral("O atleta tem inscrições duplicadas. Corrija o cadastro antes do check-in.")
        if CentralPresenca.objects.filter(rodada=rodada, jogador=inscricao.jogador, saiu_em__isnull=True).exists():
            raise RegraCentral("Esse jogador já está na fila.")
        rodada.ultima_ordem += 1
        rodada.save(update_fields=["ultima_ordem"])
        p = CentralPresenca.objects.create(rodada=rodada, inscricao=inscricao, jogador=inscricao.jogador,
            categoria=inscricao.categoria, ordem_entrada=rodada.ultima_ordem, ordem_fila=rodada.ultima_ordem,
            entrou_em=agora, fila_desde=agora, entrou_por=request.user)
        CentralMovimento.objects.create(rodada=rodada, presenca=p, tipo="CHECKIN", quando=agora,
            ordem=p.ordem_fila, operador=request.user)
        despachar(rodada,request.user)
        return f"{p.jogador.nome} realizou o check-in."
    if acao == "checkout":
        p = get_object_or_404(CentralPresenca.objects.select_for_update().select_related("jogador"),
            pk=inteiro(request.POST.get("presenca")), rodada=rodada, saiu_em__isnull=True)
        if CentralPartidaAtleta.objects.filter(presenca=p,em_quadra=True).exists():
            raise RegraCentral("O jogador está em quadra. Marque a saída ao finalizar o jogo.")
        p.saiu_em, p.saiu_por, p.motivo_saida = agora, request.user, "CHECKOUT"
        p.save(update_fields=["saiu_em", "saiu_por", "motivo_saida"])
        CentralMovimento.objects.create(rodada=rodada, presenca=p, tipo="CHECKOUT", quando=agora,
            ordem=p.ordem_fila, operador=request.user)
        despachar(rodada,request.user)
        return f"{p.jogador.nome} saiu da fila. Ordem de espera atualizada."
    if acao == "fechar":
        if rodada.presencas.filter(saiu_em__isnull=True).exists():
            raise RegraCentral("Retire os jogadores da fila antes de encerrar a rodada.")
        if rodada.partidas.filter(terminou_em__isnull=True).exists():
            raise RegraCentral("Finalize as partidas em andamento.")
        rodada.fechou_em, rodada.fechada_por, rodada.despacho_ativo = agora, request.user, False
        rodada.save(update_fields=["fechou_em", "fechada_por","despacho_ativo"])
        return "Rodada encerrada. Histórico preservado."
    raise RegraCentral("Ação inválida.")


@never_cache
@login_required(login_url="central_login")
@require_http_methods(["GET", "POST"])
def painel(request):
    if not permitido(request.user):
        raise PermissionDenied("Acesso exclusivo à central do Championship.")
    torneios = list(campeonatos().order_by("-ano", "-edicao", "-pk"))
    escolhido = request.POST.get("torneio") if request.method == "POST" else request.GET.get("torneio")
    torneio = None
    if escolhido:
        try:
            torneio = next((t for t in torneios if t.pk == inteiro(escolhido)), None)
        except RegraCentral:
            raise Http404
        if torneio is None:
            raise Http404
    elif len(torneios) == 1:
        torneio = torneios[0]
    if request.method == "POST":
        if not torneio:
            raise Http404
        try:
            messages.success(request, agir(request, torneio.pk))
        except RegraCentral as exc:
            messages.error(request, str(exc))
        except IntegrityError:
            messages.error(request, "A fila mudou durante a operação. Confira antes de tentar novamente.")
        return redirect(link_painel(torneio.pk))
    ctx = {"torneios": torneios, "torneio": torneio, "simulacao_permitida": simulacao_permitida()}
    if torneio:
        rodadas = CentralRodada.objects.filter(torneio=torneio)
        rodada = rodadas.filter(fechou_em__isnull=True).first()
        ctx.update(rodada=rodada, historico=rodadas[:20],
                   sugestao=(rodadas.filter(modo_oficial=True).order_by("-numero").values_list("numero", flat=True).first() or 0)+1)
        oficiais = CentralPartida.objects.filter(rodada__torneio=torneio,simulacao=False,jogo__isnull=False).select_related("jogo","lancador","rodada","categoria")
        recentes = list(oficiais.order_by("-terminou_em", "-pk")[:15])
        for partida in recentes:
            partida.duracao_texto = duracao_partida(partida)
        ctx.update(contestados=oficiais.filter(jogo__status="CONTESTADO"), resultados_recentes=recentes)
        if rodada:
            presentes = list(rodada.presencas.filter(saiu_em__isnull=True).select_related("jogador", "categoria"))
            presencas = fila_disponivel(rodada)
            partidas = list(CentralPartida.objects.filter(terminou_em__isnull=True).select_related("categoria","rodada").prefetch_related("atletas__presenca__jogador"))
            quadras=[]
            for n in (1,2):
                partida=next((p for p in partidas if p.quadra==n),None)
                atletas=list(partida.atletas.all()) if partida else []
                quadras.append(dict(n=n,partida=partida,outra=bool(partida and partida.rodada_id!=rodada.pk),
                    lado_a=[a for a in atletas if a.lado=="A"],lado_b=[a for a in atletas if a.lado=="B"],atletas=atletas))
            ctx.update(quadras=quadras, partidas_finalizadas=rodada.partidas.filter(terminou_em__isnull=False).count(), pode_chamar=pode_chamar(rodada))
            filas, _ = organizar_fila(presencas)
            contagem = jogos_concluidos(rodada)
            for q in quadras:
                if q["partida"] and not q["outra"]:
                    for a in q["atletas"]:
                        marcar_jogos(a, contagem, q["partida"].categoria.max_jogos_por_rodada)
            em_jogo = [p for p in partidas if p.rodada_id == rodada.pk]
            previsao = prever_chamadas(presencas, em_jogo, parceiros_usados(rodada)) if presencas else []
            prontos = [g for g in previsao if g["tipo"] == "pronto"]
            for p in presencas:
                marcar_jogos(p, contagem, p.categoria.max_jogos_por_rodada)
                try:
                    p.foto_segura = p.jogador.foto.url if p.jogador.foto else ""
                except (ValueError, AttributeError):
                    p.foto_segura = ""
            inscricoes = InscricaoTorneio.objects.filter(torneio=torneio, categoria__torneio=torneio,
                categoria__categoria__in=["A", "B", "C"], ativo=True).exclude(
                    jogador_id__in=[p.jogador_id for p in presentes]).select_related("jogador", "categoria").order_by("jogador__nome")
            ctx.update(filas=filas, prontos=prontos, previsao=previsao, inscricoes=inscricoes, quantidade=len(presencas),
                       movimentos=rodada.movimentos.select_related("presenca__jogador", "presenca__categoria")[:30])
        elif request.GET.get("historico"):
            try:
                historico_id = inteiro(request.GET["historico"])
            except RegraCentral:
                raise Http404
            anterior = get_object_or_404(rodadas, pk=historico_id)
            ctx.update(anterior=anterior, movimentos=anterior.movimentos.select_related(
                "presenca__jogador", "presenca__categoria"))
    return render(request, "central/painel.html", ctx)
