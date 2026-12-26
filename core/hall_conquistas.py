"""Hall de conquistas: leitura dos resultados, sem alterações no banco."""
from django.db.models import Count, Q
from django.shortcuts import render
from .conquistas import indexar_conquistas, resumo_conquistas
from .models import Jogador, ParticipanteJogo

DEFINICOES = (
    ('campeao', 'Campeão', 'titulos', 1, '1 ou mais títulos'),
    ('bicampeao', 'Bicampeão', 'titulos', 2, '2 ou mais títulos'),
    ('tricampeao', 'Tricampeão', 'titulos', 3, '3 ou mais títulos'),
    ('vitorias_100', '100+ Vitórias', 'vitorias', 100, '100 vitórias ou mais'),
    ('vitorias_200', '200+ Vitórias', 'vitorias', 200, '200 vitórias ou mais'),
    ('vitorias_300', '300+ Vitórias', 'vitorias', 300, '300 vitórias ou mais'),
    ('jogos_100', '100+ Jogos', 'jogos', 100, '100 jogos ou mais'),
    ('jogos_200', '200+ Jogos', 'jogos', 200, '200 jogos ou mais'),
    ('jogos_300', '300+ Jogos', 'jogos', 300, '300 jogos ou mais'),
    ('elite', 'Elite', 'elite', 70, '70% de aproveitamento, mínimo de 100 jogos'),
)


def calcular_selos(titulos, jogos, vitorias):
    aproveitamento = round(100 * vitorias / jogos, 1) if jogos else 0
    valores = {'titulos': titulos, 'jogos': jogos, 'vitorias': vitorias, 'elite': aproveitamento}
    chaves = [
        chave for chave, _, grupo, minimo, _ in DEFINICOES
        if valores[grupo] >= minimo and (grupo != 'elite' or jogos >= 100)
    ]
    return chaves, aproveitamento


def proxima_meta(jogos, vitorias):
    # Metas progressivas objetivas: prioriza a próxima faixa de vitórias,
    # depois a próxima faixa de jogos. Não inventa uma conquista de 400+.
    for meta in (100, 200, 300):
        if vitorias < meta:
            return {'atual': vitorias, 'meta': meta, 'tipo': 'vitórias',
                    'faltam': meta - vitorias, 'percentual': round(vitorias / meta * 100)}
    for meta in (100, 200, 300):
        if jogos < meta:
            return {'atual': jogos, 'meta': meta, 'tipo': 'jogos',
                    'faltam': meta - jogos, 'percentual': round(jogos / meta * 100)}
    return None


def hall_conquistas(request):
    # Mesma base histórica de títulos do ranking de Championship.
    indice, _ = indexar_conquistas()
    participacoes = (
        ParticipanteJogo.objects.filter(jogo__status='CONFIRMADO', jogo__tipo_jogo='CHAMPIONSHIP_DUPLAS')
        .order_by().values('jogador_id')
        .annotate(jogos=Count('pk'), vitorias=Count('pk', filter=Q(vencedor=True)),
                  derrotas=Count('pk', filter=Q(vencedor=False)))
    )
    por_id = {linha['jogador_id']: linha for linha in participacoes}
    jogadores = (
        Jogador.objects.filter(
            Q(pk__in=por_id.keys()) | Q(pk__in=indice.keys()) |
            Q(jogos_historicos__gt=0) | Q(vitorias_historicas__gt=0) |
            Q(derrotas_historicas__gt=0) | Q(titulos_cd__gt=0) | Q(vice_cd__gt=0)
        )
        .exclude(usuario__is_staff=True).exclude(usuario__is_superuser=True)
        .order_by('nome')
    )

    medalhas = [
        {'chave': chave, 'texto': texto, 'grupo': grupo, 'minimo': minimo,
         'regra': regra, 'imagem': 'hall_conquistas/badges/' + chave + '.webp', 'total': 0}
        for chave, texto, grupo, minimo, regra in DEFINICOES
    ]
    por_chave = {medalha['chave']: medalha for medalha in medalhas}
    lista = []
    for j in jogadores:
        linha = por_id.get(j.pk, {})
        jogos = (j.jogos_historicos or 0) + linha.get('jogos', 0)
        vitorias = (j.vitorias_historicas or 0) + linha.get('vitorias', 0)
        derrotas = (j.derrotas_historicas or 0) + linha.get('derrotas', 0)
        conquistas = resumo_conquistas(j, indice.get(j.pk, []))
        titulos = conquistas['titulos']
        chaves, aproveitamento = calcular_selos(titulos, jogos, vitorias)
        if not chaves:
            continue
        selos = [por_chave[chave] for chave in chaves]
        for selo in selos:
            selo['total'] += 1
        lista.append({
            'jogador': j, 'jogos': jogos, 'vitorias': vitorias, 'derrotas': derrotas,
            'titulos': titulos, 'aproveitamento': aproveitamento, 'selos': selos,
            'total_selos': len(selos), 'proxima': proxima_meta(jogos, vitorias),
        })

    lista.sort(key=lambda item: (-item['total_selos'], -item['titulos'], -item['vitorias'], -item['jogos'], item['jogador'].nome.casefold()))
    return render(request, 'championship/selos.html', {
        'jogadores': lista, 'medalhas': medalhas,
        'contadores': {s['chave']: s['total'] for s in medalhas},
    })
