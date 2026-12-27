"""Agrupamento somente para visualização. Nenhum confronto é criado nesta etapa."""


def organizar_fila(presencas):
    categorias = {}
    for p in sorted(presencas, key=lambda p: (p.ordem_fila, p.pk)):
        categorias.setdefault(p.categoria.categoria, []).append(p)
    grupos = []
    filas = []
    for letra, itens in sorted(categorias.items()):
        blocos = []
        for i in range(0, len(itens), 4):
            jogadores = itens[i:i + 4]
            completo = len(jogadores) == 4
            grupo = dict(letra=letra, numero=i // 4 + 1, jogadores=jogadores,
                         completo=completo, faltam=4-len(jogadores),
                         prioridade=jogadores[-1].ordem_fila if completo else None)
            blocos.append(grupo)
            if completo:
                grupos.append(grupo)
        filas.append(dict(letra=letra, total=len(itens), grupos=blocos))
    # A categoria que completou quatro primeiro tem prioridade, sem perder
    # a ordem individual de quem está em um grupo ainda incompleto.
    grupos.sort(key=lambda g: g["prioridade"])
    return filas, grupos
