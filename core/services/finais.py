"""Sorteios do Championship: os jogos continuam usando o fluxo normal de resultados."""
from itertools import permutations
from random import SystemRandom

from django.db import transaction
from django.db.models import Q

from core.models import CategoriaTorneio, Jogo, RankingJogador, SorteioChampionship

RAND = SystemRandom()


def fases(categoria):
    return ('SEMI', 'FINAL') if categoria.categoria == 'A' else ('QUARTAS', 'SEMI', 'FINAL')


def chave(duplas):
    return frozenset(frozenset(dupla) for dupla in duplas)


def validar(confrontos, atletas, proibidas, direta, fase):
    """Verifica a composição, inclusive na edição manual."""
    n = len(atletas)
    if n not in (4, 8) or len(confrontos) != n // 4:
        raise ValueError('Quantidade de confrontos inválida.')
    usados = []
    bloqueadas = {frozenset(d) for d in proibidas}
    for confronto in confrontos:
        if len(confronto) != 2 or any(len(d) != 2 for d in confronto):
            raise ValueError('Cada confronto deve ter duas duplas completas.')
        for dupla in confronto:
            usados.extend(dupla)
            if frozenset(dupla) in bloqueadas:
                raise ValueError('Não é permitido repetir uma dupla da fase anterior.')
    if len(usados) != len(set(usados)) or sorted(usados) != sorted(atletas):
        raise ValueError('Utilize todos os atletas habilitados, uma única vez.')
    if fase == 'FINAL' and direta and frozenset(direta) not in chave(confrontos[0]):
        raise ValueError('Os dois primeiros colocados precisam formar a dupla da final.')


def sortear(atletas, proibidas=(), direta=(), fase='SEMI'):
    atletas = list(atletas)
    if len(atletas) not in (4, 8) or len(set(atletas)) != len(atletas):
        raise ValueError('O sorteio exige quatro ou oito atletas distintos.')
    if fase == 'FINAL' and direta:
        confrontos = [[list(direta), [a for a in atletas if a not in direta]]]
        validar(confrontos, atletas, proibidas, direta, fase)
        return confrontos
    # Ordem aleatória dos candidatos; para quatro atletas, sorteia entre as
    # duas novas combinações possíveis, sem repetir os parceiros anteriores.
    RAND.shuffle(atletas)
    for ordem in permutations(atletas):
        confrontos = [[list(ordem[i:i+2]), list(ordem[i+2:i+4])] for i in range(0, len(ordem), 4)]
        try:
            validar(confrontos, atletas, proibidas, direta, fase)
        except ValueError:
            continue
        return confrontos
    raise ValueError('Não foi possível sortear sem repetir uma dupla.')


def _verificar_categoria(categoria):
    torneio = categoria.torneio
    if not (torneio.ativo and torneio.usar_sorteios_finais and torneio.tipo == 'RANKING'
            and torneio.disputa == 'DUPLAS' and torneio.status == 'FASE_FINAIS'):
        raise ValueError('Ative os sorteios de finais e coloque o Championship ativo em fase finais.')
    if categoria.categoria not in ('A', 'B', 'C'):
        raise ValueError('Categoria não suportada.')
    if categoria.classificados_finais != (8 if categoria.categoria == 'A' else 10):
        raise ValueError('Configure 8 classificados na A ou 10 nas categorias B/C.')
    if categoria.categoria in ('B', 'C') and categoria.promovidos != 2:
        raise ValueError('Configure dois promovidos na categoria.')


def _jogos_fase(categoria, fase):
    return Jogo.objects.filter(torneio=categoria.torneio, categoria=categoria,
        tipo_jogo='CHAMPIONSHIP_DUPLAS', fase=fase).prefetch_related('participantes', 'sets')


def _chave_jogo(jogo):
    participantes = list(jogo.participantes.all())
    a = [p.jogador_id for p in participantes if p.lado == 'A']
    b = [p.jogador_id for p in participantes if p.lado == 'B']
    if len(a) != 2 or len(b) != 2 or len(set(a+b)) != 4:
        raise ValueError('Há um jogo registrado com participantes inválidos.')
    return chave([a, b])


def _vencedores(sorteio):
    if not sorteio.publicado:
        raise ValueError('Publique o sorteio anterior primeiro.')
    jogos = list(_jogos_fase(sorteio.categoria, sorteio.fase))
    if len(jogos) != len(sorteio.confrontos):
        raise ValueError('Aguarde o registro e a confirmação de todos os jogos da fase anterior.')
    vencedores = []
    for confronto in sorteio.confrontos:
        correspondentes = [j for j in jogos if _chave_jogo(j) == chave(confronto)]
        if len(correspondentes) != 1 or correspondentes[0].status != 'CONFIRMADO':
            raise ValueError('Há confronto sem resultado confirmado ou duplicado na fase anterior.')
        jogo = correspondentes[0]
        lado = jogo.vencedor_lado()
        if not lado:
            raise ValueError('Há jogo sem vencedor definido na fase anterior.')
        dupla = [p.jogador_id for p in jogo.participantes.all() if p.lado == lado]
        vencedores.append(dupla)
    return vencedores


def contexto(categoria, fase):
    _verificar_categoria(categoria)
    sequencia = fases(categoria)
    if fase not in sequencia:
        raise ValueError('Fase inválida para esta categoria.')
    i = sequencia.index(fase)
    if i == 0:
        if Jogo.objects.filter(torneio=categoria.torneio, categoria=categoria,
            tipo_jogo='CHAMPIONSHIP_DUPLAS').filter(Q(fase='') | Q(fase__isnull=True)).exclude(status='CONFIRMADO').exists():
            raise ValueError('Resolva os resultados pendentes ou contestados da classificatória.')
        n = categoria.classificados_finais
        ranking = list(RankingJogador.objects.filter(torneio=categoria.torneio, categoria=categoria,
            jogador__inscricaotorneio__torneio=categoria.torneio,
            jogador__inscricaotorneio__categoria=categoria,
            jogador__inscricaotorneio__ativo=True).distinct().order_by('posicao', 'jogador_id')[:n])
        if len(ranking) != n or [r.posicao for r in ranking] != list(range(1, n+1)) or not any(r.pontos > 0 for r in ranking):
            raise ValueError('A classificação válida não está completa.')
        atletas = [r.jogador_id for r in ranking]
        direta = atletas[:2] if categoria.categoria != 'A' else []
        return atletas[len(direta):], [], direta
    anterior = SorteioChampionship.objects.filter(categoria=categoria, fase=sequencia[i-1]).first()
    if anterior is None:
        raise ValueError('Gere primeiro o sorteio da fase anterior.')
    v = _vencedores(anterior)
    direta = anterior.dupla_direta
    if fase == 'FINAL' and direta:
        if len(v) != 1:
            raise ValueError('A semifinal deve determinar uma dupla vencedora.')
        return direta + v[0], [], direta
    if len(v) != 2:
        raise ValueError('São necessárias duas duplas vencedoras para o novo sorteio.')
    return v[0] + v[1], v, direta


@transaction.atomic
def gerar_proximo(categoria):
    categoria = CategoriaTorneio.objects.select_for_update().get(pk=categoria.pk)
    _verificar_categoria(categoria)
    for fase in fases(categoria):
        existente = SorteioChampionship.objects.filter(categoria=categoria, fase=fase).first()
        if existente is not None:
            if not existente.publicado:
                raise ValueError('Há um sorteio em rascunho; edite ou publique antes de avançar.')
            _vencedores(existente)
            continue
        if _jogos_fase(categoria, fase).exists():
            raise ValueError('Já há partidas desta fase; não gere outro sorteio.')
        atletas, proibidas, direta = contexto(categoria, fase)
        return SorteioChampionship.objects.create(categoria=categoria, fase=fase,
            atletas=atletas, duplas_proibidas=proibidas, dupla_direta=direta,
            confrontos=sortear(atletas, proibidas, direta, fase))
    raise ValueError('Todas as fases foram concluídas.')


@transaction.atomic
def refazer(sorteio):
    CategoriaTorneio.objects.select_for_update().get(pk=sorteio.categoria_id)
    s = SorteioChampionship.objects.select_for_update().get(pk=sorteio.pk)
    if s.publicado or _jogos_fase(s.categoria, s.fase).exists():
        raise ValueError('Não se pode refazer um sorteio publicado ou com jogo registrado.')
    s.atletas, s.duplas_proibidas, s.dupla_direta = contexto(s.categoria, s.fase)
    s.confrontos = sortear(s.atletas, s.duplas_proibidas, s.dupla_direta, s.fase)
    s.save(update_fields=['atletas', 'duplas_proibidas', 'dupla_direta', 'confrontos'])


@transaction.atomic
def publicar(sorteio):
    CategoriaTorneio.objects.select_for_update().get(pk=sorteio.categoria_id)
    s = SorteioChampionship.objects.select_for_update().get(pk=sorteio.pk)
    if s.publicado or _jogos_fase(s.categoria, s.fase).exists():
        raise ValueError('Sorteio já publicado ou fase com jogo registrado.')
    atuais = contexto(s.categoria, s.fase)
    if (sorted(atuais[0]) != sorted(s.atletas)
        or chave(atuais[1]) != chave(s.duplas_proibidas)
        or set(atuais[2]) != set(s.dupla_direta)):
        raise ValueError('Os classificados mudaram; refaça o sorteio antes de publicar.')
    validar(s.confrontos, s.atletas, s.duplas_proibidas, s.dupla_direta, s.fase)
    s.publicado = True
    s.save(update_fields=['publicado'])


def validar_lancamento(categoria, fase, lado_a, lado_b):
    """Chamado dentro da transação de lançamento; impede confronto não sorteado/duplicado."""
    categoria = CategoriaTorneio.objects.select_for_update().get(pk=categoria.pk)
    _verificar_categoria(categoria)
    s = SorteioChampionship.objects.filter(categoria=categoria, fase=fase, publicado=True).first()
    if s is None:
        raise ValueError('A organização ainda não publicou o sorteio desta fase.')
    atuais = contexto(categoria, fase)
    if (sorted(atuais[0]) != sorted(s.atletas)
        or chave(atuais[1]) != chave(s.duplas_proibidas)
        or set(atuais[2]) != set(s.dupla_direta)):
        raise ValueError('Os classificados mudaram após a publicação; contate a organização.')
    pretendido = chave([lado_a, lado_b])
    if len(set(lado_a + lado_b)) != 4 or pretendido not in {chave(c) for c in s.confrontos}:
        raise ValueError('O confronto informado não corresponde ao sorteio oficial.')
    for jogo in _jogos_fase(categoria, fase):
        if _chave_jogo(jogo) == pretendido:
            raise ValueError('Este confronto já foi lançado. Confira os resultados pendentes ou confirmados.')
