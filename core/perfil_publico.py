from collections import defaultdict

from django.http import Http404
from django.shortcuts import get_object_or_404, render

from .models import Jogador, ParticipanteJogo
from .conquistas import indexar_conquistas, resumo_conquistas

MODALIDADES = (
    ('simples', 'Simples', ('SIMPLES', 'CHAMPIONSHIP_SIMPLES')),
    ('duplas', 'Duplas amistosos', ('AMISTOSO_DUPLAS',)),
    ('champ', 'Championship Duplas', ('CHAMPIONSHIP_DUPLAS',)),
)
TIPOS = {tipo: chave for chave, _, tipos in MODALIDADES for tipo in tipos}


def resumir_partidas(linhas, jogador_id, ano=None):
    """Uma partida por ID; cada outro atleta conta uma vez por partida."""
    grupos = {
        chave: dict(chave=chave, titulo=titulo, jogos=0, vitorias=0,
                    derrotas=0, parceiros={}, adversarios={})
        for chave, titulo, _ in MODALIDADES
    }
    partidas = defaultdict(list)
    for linha in linhas:
        partidas[linha['jogo_id']].append(linha)
    for participantes in partidas.values():
        pessoa = next((p for p in participantes if p['jogador_id'] == jogador_id), None)
        if not pessoa or (ano and pessoa['jogo__data_jogo'].year != ano):
            continue
        grupo = grupos[TIPOS[pessoa['jogo__tipo_jogo']]]
        ganhou = bool(pessoa['vencedor'])
        grupo['jogos'] += 1
        grupo['vitorias'] += int(ganhou)
        grupo['derrotas'] += int(not ganhou)
        vistos = {jogador_id}
        for p in participantes:
            pid = p['jogador_id']
            if pid in vistos:
                continue
            vistos.add(pid)
            papel = 'parceiros' if p['lado'] == pessoa['lado'] else 'adversarios'
            if papel == 'parceiros' and grupo['chave'] == 'simples':
                continue
            item = grupo[papel].setdefault(pid, dict(jogos=0, vitorias=0, derrotas=0))
            item['jogos'] += 1
            item['vitorias'] += int(ganhou)
            item['derrotas'] += int(not ganhou)
    for grupo in grupos.values():
        grupo['pessoas'] = len(set(grupo['parceiros']) | set(grupo['adversarios']))
        grupo['total_parceiros'] = len(grupo['parceiros'])
        grupo['total_adversarios'] = len(grupo['adversarios'])
        grupo['aproveitamento'] = round(100 * grupo['vitorias'] / grupo['jogos']) if grupo['jogos'] else 0
    return list(grupos.values())


def perfil_atleta_publico(request, jogador_id):
    atleta = get_object_or_404(
        Jogador.objects.only('id', 'nome', 'foto', 'categoria', 'jogos_historicos', 'titulos_cd', 'vice_cd'),
        pk=jogador_id,
    )
    jogos_ids = ParticipanteJogo.objects.filter(
        jogador_id=jogador_id, jogo__status='CONFIRMADO',
        jogo__tipo_jogo__in=TIPOS,
    ).order_by().values('jogo_id')
    linhas = list(
        ParticipanteJogo.objects.filter(jogo_id__in=jogos_ids,
                                       jogo__status='CONFIRMADO')
        .order_by('jogo_id', 'pk')
        .values('jogo_id', 'jogador_id', 'lado', 'vencedor',
                'jogo__tipo_jogo', 'jogo__data_jogo')
    )
    # Só perfis de atletas com atividade esportiva pública no portal.
    # Cadastros novos, sem partidas ou histórico, não são publicados.
    indice_conquistas, _ = indexar_conquistas()
    conquistas = resumo_conquistas(atleta, indice_conquistas.get(atleta.pk, []))
    if not linhas and not atleta.jogos_historicos and not conquistas['titulos'] and not conquistas['vices']:
        raise Http404('Perfil esportivo indisponível.')
    anos = sorted({p['jogo__data_jogo'].year for p in linhas}, reverse=True)
    ano_selecionado = next((a for a in anos if str(a) == request.GET.get('ano')), None)
    grupos = resumir_partidas(linhas, jogador_id, ano_selecionado)
    ids = {pid for g in grupos for papel in ('parceiros', 'adversarios') for pid in g[papel]}
    atletas = Jogador.objects.only('id', 'nome', 'foto').in_bulk(ids)
    for g in grupos:
        for papel, titulo in (('parceiros', 'Parceiros de dupla'), ('adversarios', 'Adversários')):
            lista = [
                dict(jogador=atletas[pid], **dados)
                for pid, dados in g[papel].items() if pid in atletas
            ]
            lista.sort(key=lambda r: (-r['jogos'], r['jogador'].nome.casefold(), r['jogador'].pk))
            if papel == 'parceiros':
                g['lista_parceiros'] = lista
            else:
                g['lista_adversarios'] = lista
        g['listas'] = [
            dict(titulo='Parceiros de dupla', linhas=g['lista_parceiros']),
            dict(titulo='Adversários', linhas=g['lista_adversarios']),
        ] if g['chave'] != 'simples' else [
            dict(titulo='Adversários de simples', linhas=g['lista_adversarios'])
        ]
    adicionar_historico_publico(grupos, jogos_ids, jogador_id, ano_selecionado)
    total = sum(g['jogos'] for g in grupos)
    vitorias = sum(g['vitorias'] for g in grupos)
    return render(request, 'jogador/perfil_publico.html', {
        'atleta': atleta, 'modalidades': grupos, 'anos': anos, 'conquistas': conquistas,
        'ano_selecionado': ano_selecionado, 'total': total,
        'vitorias': vitorias, 'derrotas': total - vitorias,
        'aproveitamento': round(100 * vitorias / total) if total else 0,
        'historico': atleta.jogos_historicos if ano_selecionado is None else 0,
    })

# Histórico público, agrupado pela modalidade e pela categoria de cada partida.
def adicionar_historico_publico(grupos, jogos_ids, jogador_id, ano=None):
    from .models import Jogo

    partidas = Jogo.objects.filter(
        pk__in=jogos_ids, status='CONFIRMADO', tipo_jogo__in=TIPOS,
    )
    if ano is not None:
        partidas = partidas.filter(data_jogo__year=ano)
    partidas = partidas.select_related('categoria', 'torneio').prefetch_related(
        'participantes__jogador', 'sets',
    ).order_by('-data_jogo', '-pk')
    por_modalidade = {g['chave']: {} for g in grupos}

    for jogo in partidas:
        participantes = sorted(jogo.participantes.all(), key=lambda p: p.pk)
        atleta = next((p for p in participantes if p.jogador_id == jogador_id), None)
        if not atleta:
            continue
        chave = TIPOS[jogo.tipo_jogo]
        categoria = jogo.categoria.categoria if jogo.categoria_id else ''
        if categoria:
            titulo = 'Categoria ' + categoria
        elif chave == 'champ':
            titulo = 'Sem categoria informada'
        elif jogo.tipo_jogo == 'CHAMPIONSHIP_SIMPLES':
            titulo = 'Championship Simples'
        else:
            titulo = 'Jogos amistosos'
        bloco = por_modalidade[chave].setdefault(titulo, [])
        equipe, adversarios, vistos = [], [], set()
        for p in participantes:
            if p.jogador_id in vistos:
                continue
            vistos.add(p.jogador_id)
            alvo = equipe if p.lado == atleta.lado else adversarios
            alvo.append(p.jogador.nome)
        placares = []
        for s in sorted(jogo.sets.all(), key=lambda s: (s.numero_set, s.pk)):
            if atleta.lado == 'A':
                a,b = s.games_lado_a,s.games_lado_b
                ta,tb = s.tiebreak_lado_a,s.tiebreak_lado_b
            else:
                a,b = s.games_lado_b,s.games_lado_a
                ta,tb = s.tiebreak_lado_b,s.tiebreak_lado_a
            placar = f'{a}x{b}'
            if s.teve_tiebreak and ta is not None and tb is not None:
                placar += f' ({ta}x{tb})'
            placares.append(placar)
        bloco.append({
            'data': jogo.data_jogo,
            'equipe': ' / '.join(equipe),
            'adversarios': ' / '.join(adversarios),
            'placares': placares,
            'vitoria': atleta.vencedor,
            'torneio': jogo.torneio.nome if jogo.torneio_id else '',
            'fase': jogo.get_fase_display() if jogo.fase else '',
            'rodada': jogo.rodada,
            'tipo': jogo.get_tipo_jogo_display(),
        })
    for g in grupos:
        blocos = por_modalidade[g['chave']]
        g['historico_grupos'] = [
            {'titulo': titulo, 'partidas': blocos[titulo]}
            for titulo in sorted(blocos, key=lambda t: (not t.startswith('Categoria '), t))
        ]
        g['historico_total'] = sum(len(b['partidas']) for b in g['historico_grupos'])
