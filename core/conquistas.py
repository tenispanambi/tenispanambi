"""Conquistas por categoria; totais históricos preservados, sem dupla soma."""
from collections import defaultdict
from .models import CampeaoTorneio, Jogador

CATEGORIAS = ('A', 'B', 'C')
CAMPOS = ('campeao_1_jogador', 'campeao_2_jogador',
          'finalista_1_jogador', 'finalista_2_jogador')


def indexar_conquistas(registros=None):
    """Agrupa por edição/categoria. Duplicatas conflitantes ficam para revisão."""
    if registros is None:
        registros = CampeaoTorneio.objects.all().order_by('edicao', 'categoria', 'pk')
    eventos = defaultdict(list)
    for r in registros:
        if r.categoria in CATEGORIAS:
            eventos[(r.edicao, r.categoria)].append(r)
    indice = defaultdict(list)
    conflitos = []
    for (edicao, categoria), itens in eventos.items():
        # Uma única final por categoria/edição. Registros idênticos contam uma vez.
        def assinatura(r):
            return (tuple(sorted((getattr(r, c+'_id') or 0) for c in CAMPOS[:2])),
                    tuple(sorted((getattr(r, c+'_id') or 0) for c in CAMPOS[2:])))
        if len({assinatura(r) for r in itens}) > 1:
            conflitos.append((edicao, categoria))
            continue
        r = max(itens, key=lambda x: (x.data_final, x.pk))
        legado = any(x.contado_historico for x in itens)
        campeoes, vices = map(set, assinatura(r))
        campeoes.discard(0)
        vices.discard(0)
        # Dados inconsistentes: não atribuir dois resultados ao mesmo jogador.
        if campeoes & vices:
            conflitos.append((edicao, categoria))
            continue
        for papel, jogadores in (('Campeão', campeoes), ('Vice-campeão', vices)):
            for jogador_id in jogadores:
                indice[jogador_id].append({
                    'edicao': edicao, 'categoria': categoria, 'data': r.data_final,
                    'papel': papel, 'legado': legado,
                })
    for itens in indice.values():
        itens.sort(key=lambda c: (c['edicao'], c['data'], c['categoria']), reverse=True)
    return dict(indice), conflitos


def resumo_conquistas(jogador, registros=()):
    titulos = {c: 0 for c in CATEGORIAS}
    vices = {c: 0 for c in CATEGORIAS}
    antigos_t = antigos_v = novos_t = novos_v = 0
    for r in registros:
        if r['papel'] == 'Campeão':
            titulos[r['categoria']] += 1
            antigos_t += int(r['legado'])
            novos_t += int(not r['legado'])
        else:
            vices[r['categoria']] += 1
            antigos_v += int(r['legado'])
            novos_v += int(not r['legado'])
    manual_t = max(0, jogador.titulos_cd or 0)
    manual_v = max(0, jogador.vice_cd or 0)
    # Os totais manuais são a base anterior à implantação.
    # Reconhecer uma final antiga não soma de novo um título já registrado.
    # Novas finais não incluídas nessa base acrescentam uma conquista.
    sem_t = max(0, manual_t - antigos_t)
    sem_v = max(0, manual_v - antigos_v)
    return {
        'titulos': max(manual_t, antigos_t) + novos_t,
        'vices': max(manual_v, antigos_v) + novos_v,
        'categorias': [{'categoria': c, 'titulos': titulos[c], 'vices': vices[c]} for c in CATEGORIAS],
        'sem_categoria_titulos': sem_t, 'sem_categoria_vices': sem_v,
        'historico': registros,
        'divergencia_titulos': antigos_t - manual_t,
        'divergencia_vices': antigos_v - manual_v,
    }


def auditar_conquistas():
    """Diagnóstico somente leitura, executável no shell Django."""
    registros = list(CampeaoTorneio.objects.all())
    indice, conflitos = indexar_conquistas(registros)
    pendentes = 0
    print('=== VÍNCULOS PENDENTES ===')
    for r in registros:
        for campo in CAMPOS:
            if not getattr(r, campo+'_id'):
                pendentes += 1
                nome = getattr(r, campo.removesuffix('_jogador'))
                print(f'ID {r.pk} | edição {r.edicao} | categoria {r.categoria} | {campo}: {nome}')
    print(f'Pendências: {pendentes}')
    print('=== FINAIS CONFLITANTES (não contabilizadas até revisão) ===')
    for edicao, categoria in conflitos:
        print(f'Edição {edicao} / Categoria {categoria}')
    print('=== DIFERENÇAS ENTRE BASE MANUAL E MURAL ANTIGO ===')
    for j in Jogador.objects.only('id','nome','titulos_cd','vice_cd').order_by('nome'):
        r = resumo_conquistas(j, indice.get(j.pk, []))
        if r['divergencia_titulos'] or r['divergencia_vices']:
            print(f'{j.nome} (ID {j.pk}): títulos manual {j.titulos_cd}, diferença mural antigo {r["divergencia_titulos"]:+}; vices manual {j.vice_cd}, diferença {r["divergencia_vices"]:+}')
    print('Auditoria concluída. Nenhum dado foi alterado.')
