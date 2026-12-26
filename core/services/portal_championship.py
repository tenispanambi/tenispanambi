"""Consultas somente leitura para a central Championship."""
from collections import Counter, defaultdict
from django.db.models import Q
from core.models import (CategoriaTorneio, InscricaoTorneio, Jogo, Jogador, RankingJogador,
                         SorteioChampionship, SetJogo)


def _chave(duplas):
    return frozenset(frozenset(d) for d in duplas)


def _partes(jogo):
    ps = list(jogo.participantes.all())
    return [[p.jogador for p in ps if p.lado == lado] for lado in ('A', 'B')]


def _placar(jogo):
    return ' / '.join(f'{s.games_lado_a}x{s.games_lado_b}' for s in sorted(jogo.sets.all(), key=lambda s: s.numero_set))


def _zona(c, pos, total, iniciado):
    if not iniciado or not pos:
        return ''
    if c.categoria in ('B', 'C') and pos <= min(c.promovidos or 0, c.classificados_finais or 0):
        return 'acesso'
    if pos <= (c.classificados_finais or 0):
        return 'classifica'
    if c.categoria != 'C' and c.rebaixados and pos > total - c.rebaixados:
        return 'queda'
    return ''


def central(torneio, resumido=False, rodada=None):
    if not torneio:
        return None
    configs = list(CategoriaTorneio.objects.filter(torneio=torneio).order_by('categoria','id'))
    cfg = {c.pk:c for c in configs}
    inscritos = defaultdict(dict)
    for i in InscricaoTorneio.objects.filter(torneio=torneio, ativo=True).select_related('jogador'):
        inscritos[i.categoria_id][i.jogador_id] = i.jogador
    rankings = defaultdict(dict)
    for r in RankingJogador.objects.filter(torneio=torneio).select_related('jogador').order_by('posicao','jogador_id'):
        rankings[r.categoria_id][r.jogador_id] = r
    base = Jogo.objects.filter(torneio=torneio)
    regulares = list(base.filter(status='CONFIRMADO',tipo_jogo='CHAMPIONSHIP_DUPLAS',rodada__gt=0)
                     .filter(Q(fase__isnull=True)|Q(fase=''))
                     .prefetch_related('participantes','sets').order_by('rodada','id'))
    rodadas = sorted({j.rodada for j in regulares})
    ultima = rodadas[-1] if rodadas else None
    # Reproduz o cálculo da fase regular: até o limite de partidas por rodada.
    por_atleta = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for jogo in regulares:
        c = cfg.get(jogo.categoria_id)
        if not c:
            continue
        sets = list(jogo.sets.all())
        games = {'A':sum(s.games_lado_a for s in sets),'B':sum(s.games_lado_b for s in sets)}
        vistos = set()
        for p in jogo.participantes.all():
            if p.jogador_id in vistos or p.lado not in games:
                continue
            vistos.add(p.jogador_id)
            if p.jogador_id not in inscritos[c.pk] and not (
                torneio.status == 'ENCERRADO' and p.jogador_id in rankings[c.pk]):
                continue
            item = por_atleta[(c.pk,p.jogador_id)][jogo.rodada]
            if item[1] >= c.max_jogos_por_rodada:
                continue
            item[0] += (20 if p.vencedor else 5) + games[p.lado]
            item[1] += 1
    categorias = []
    for c in configs:
        atletas = dict(inscritos[c.pk])
        atletas.update({i:r.jogador for i,r in rankings[c.pk].items()})
        tem = any(p[1] for (cat,_), rounds in por_atleta.items() if cat==c.pk for p in rounds.values())
        tem = tem or (torneio.status == 'ENCERRADO' and any(r.pontos > 0 for r in rankings[c.pk].values()))
        linhas = []
        for jid,j in atletas.items():
            r = rankings[c.pk].get(jid)
            pos = r.posicao if r and tem and r.posicao > 0 else None
            anterior = r.posicao_anterior if r and pos else 0
            delta = anterior-pos if anterior and pos else 0
            pontos_rodadas = por_atleta.get((c.pk,jid),{})
            melhores = sorted(pontos_rodadas, key=lambda k:(-pontos_rodadas[k][0], k))
            if c.melhores_resultados and c.melhores_resultados>0:
                melhores = melhores[:c.melhores_resultados]
            validas = set(melhores)
            pontos = r.pontos if r else 0
            aproveitamento = r.aproveitamento if r else 0
            linhas.append(dict(jogador=j, jogador_id=jid, categoria_id=c.pk, pos=pos, delta=delta,
                pontos=pontos, v=r.vitorias if r else 0, d=r.derrotas if r else 0,
                aproveitamento=aproveitamento, barra=max(0,min(100,round(aproveitamento))),
                zona=_zona(c,pos,len(atletas),tem), validas=len(validas),
                disputadas=len(pontos_rodadas), descartadas=len(pontos_rodadas)-len(validas),
                pontos_ultima=pontos_rodadas[ultima][0] if ultima in pontos_rodadas else None,
                ultima_valida=ultima in validas,
                celulas=[dict(rodada=n,pontos=pontos_rodadas[n][0] if n in pontos_rodadas else None,
                              jogou=n in pontos_rodadas, conta=n in validas) for n in rodadas] if not resumido else []))
        linhas.sort(key=lambda r:(r['pos'] if r['pos'] else 999999,r['jogador'].nome.casefold(),r['jogador_id']))
        destaques = sorted([r for r in linhas if r['pontos_ultima'] is not None],
                          key=lambda r:(-r['pontos_ultima'],r['jogador'].nome.casefold()))
        categorias.append(dict(letra=c.categoria,config=c,linhas=linhas,top=linhas[:5],destaques=destaques[:3],
            total=len(linhas), iniciado=tem))
    previstas = torneio.total_rodadas or 0
    progresso = min(100,round((len(rodadas)/previstas)*100)) if previstas else None
    limites = sorted({c.melhores_resultados for c in configs if c.melhores_resultados and c.melhores_resultados>0})
    resultado = dict(categorias=categorias,rodadas=rodadas,ultima=ultima,quant_rodadas=len(rodadas),
        total_jogos=base.filter(status='CONFIRMADO').count(),atletas=len({j for a in inscritos.values() for j in a}|{j for a in rankings.values() for j in a}),
        progresso=progresso,previstas=previstas,limite=limites[0] if len(limites)==1 else None,torneio=torneio,
        campeonato=torneio.tipo=='RANKING' and torneio.disputa=='DUPLAS' or bool(regulares))
    if resumido:
        return resultado
    try:
        rodada = int(rodada)
    except (ValueError, TypeError):
        rodada = None
    if rodada not in rodadas:
        rodada = None
    resultado['rodada_filtro'] = rodada
    ultimos = base.filter(status='CONFIRMADO').select_related('categoria').prefetch_related('participantes__jogador','sets').order_by('-data_jogo','-id')
    if rodada:
        ultimos = ultimos.filter(rodada=rodada,tipo_jogo='CHAMPIONSHIP_DUPLAS').filter(Q(fase__isnull=True)|Q(fase=''))
    else:
        ultimos = ultimos[:20]
    resultado['jogos'] = [dict(jogo=j,lado_a=_partes(j)[0],lado_b=_partes(j)[1],placar=_placar(j),vencedor=j.vencedor_lado()) for j in ultimos]
    placares=Counter()
    for a,b in SetJogo.objects.filter(jogo__torneio=torneio,jogo__status='CONFIRMADO').values_list('games_lado_a','games_lado_b'):
        placares[f'{max(a,b)}x{min(a,b)}']+=1
    resultado['placares']=placares.most_common(5)
    resultado['finais']=finais_publicadas(torneio)
    return resultado


def finais_publicadas(torneio):
    sorteios=list(SorteioChampionship.objects.filter(categoria__torneio=torneio,publicado=True).select_related('categoria').order_by('categoria__categoria','criado_em','pk'))
    if not sorteios:
        return []
    ids={a for s in sorteios for c in s.confrontos for d in c for a in d}
    atletas=Jogador.objects.in_bulk(ids)
    resultados=defaultdict(list)
    for j in Jogo.objects.filter(torneio=torneio,tipo_jogo='CHAMPIONSHIP_DUPLAS',fase__in=['QUARTAS','SEMI','FINAL']).prefetch_related('participantes','sets'):
        ps=list(j.participantes.all())
        ca=[[p.jogador_id for p in ps if p.lado==l] for l in ('A','B')]
        if len(ca[0])==len(ca[1])==2:
            resultados[(j.categoria_id,j.fase,_chave(ca))].append((j,ca))
    saida=[]
    for s in sorteios:
        confrontos=[]
        for c in s.confrontos:
            jogos=resultados.get((s.categoria_id,s.fase,_chave(c)),[])
            jogo, ca = jogos[0] if len(jogos)==1 else (None,[])
            status='Aguardando lançamento'
            placar=''
            vencedor=''
            if len(jogos)>1: status='Em revisão'
            elif jogo:
                status=jogo.get_status_display()
                if jogo.status=='CONFIRMADO':
                    placar=_placar(jogo)
                    lado=jogo.vencedor_lado()
                    if lado:
                        w=ca[0 if lado=='A' else 1]
                        vencedor='A' if set(w)==set(c[0]) else 'B'
                        if set(ca[0])!=set(c[0]):
                            placar=' / '.join(f'{z.games_lado_b}x{z.games_lado_a}' for z in sorted(jogo.sets.all(),key=lambda z:z.numero_set))
            confrontos.append(dict(a=[atletas.get(i) for i in c[0]],b=[atletas.get(i) for i in c[1]],
                ids_a=c[0],ids_b=c[1],status=status,placar=placar,vencedor=vencedor,lancado=bool(jogos)))
        saida.append(dict(categoria=s.categoria.categoria,categoria_id=s.categoria_id,fase=s.fase,
            fase_nome=s.get_fase_display(),confrontos=confrontos))
    return saida


def jogos_lancaveis(torneio,categoria,jogador):
    if not torneio or not categoria or not torneio.usar_sorteios_finais or torneio.status!='FASE_FINAIS':
        return []
    opcoes=[]
    for etapa in finais_publicadas(torneio):
        if etapa['categoria_id']!=categoria.pk: continue
        for c in etapa['confrontos']:
            if c['lancado']: continue
            if jogador.pk in c['ids_a']:
                propria,contra=c['a'],c['b']
            elif jogador.pk in c['ids_b']:
                propria,contra=c['b'],c['a']
            else: continue
            if any(j is None for j in propria+contra): continue
            parceiro=next(j for j in propria if j.pk!=jogador.pk)
            opcoes.append(dict(fase=etapa['fase'],fase_nome=etapa['fase_nome'],parceiro=parceiro,
                               adversario1=contra[0],adversario2=contra[1]))
    return opcoes
