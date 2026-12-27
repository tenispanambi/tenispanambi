from django.contrib import admin
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from .central_models import CentralPartida
from .central_admin import central_vinculado, operacao_admin

from .models import (
    Jogador,
    NovoCadastro,
    Torneio,
    CategoriaTorneio,
    InscricaoTorneio,
    Jogo,
    ParticipanteJogo,
    SetJogo,
    RankingJogador,
    CampeaoTorneio,
    Quadra,
    ConfiguracaoHorarioQuadra,
    ReservaQuadra,
    RegistroTorneio,
    ResultadoTorneio,
    BannerSite,
    EventoCalendario,
    Notificacao,
)

from .services.ranking import recalcular_ranking


class ParticipanteInline(admin.TabularInline):
    model = ParticipanteJogo
    extra = 4


class SetInline(admin.TabularInline):
    model = SetJogo
    extra = 3


class LeituraCentralMixin:
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ParticipanteCentralInline(LeituraCentralMixin, ParticipanteInline):
    pass


class SetCentralInline(LeituraCentralMixin, SetInline):
    pass


@admin.register(Jogador)
class JogadorAdmin(admin.ModelAdmin):
    list_display = (
        'novo_cadastro',
        'nome',
        'categoria',
        'nivel',
        'cidade',
        'criado_em',
        'ativo',
    )

    list_filter = (
        'cadastro_revisado',
        'ativo',
        'categoria',
        'nivel',
        'cidade',
    )

    search_fields = (
        'nome',
        'cidade',
        'email',
        'instagram',
        'usuario__username',
    )

    ordering = (
        'cadastro_revisado',
        '-criado_em',
    )

    list_per_page = 30

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        for campo in ('titulos_cd', 'vice_cd'):
            if campo in form.base_fields:
                form.base_fields[campo].help_text = 'Total histórico anterior à implantação dos vínculos. Novas conquistas são calculadas pelo mural; não some aqui.'
        return form

    def novo_cadastro(self, obj):
        if not obj.cadastro_revisado:
            return "🟡 Novo cadastro"
        return "✅ Revisado"

    novo_cadastro.short_description = "Status"


@admin.register(NovoCadastro)
class NovoCadastroAdmin(admin.ModelAdmin):
    list_display = (
        'nome',
        'categoria',
        'nivel',
        'cidade',
        'email',
        'criado_em',
    )

    list_filter = (
        'categoria',
        'nivel',
        'cidade',
    )

    search_fields = (
        'nome',
        'email',
        'cidade',
        'usuario__username',
    )

    ordering = (
        '-criado_em',
    )

    list_per_page = 30

    actions = ['aprovar_jogadores']

    @admin.action(description="✅ Marcar como revisado")
    def aprovar_jogadores(self, request, queryset):
        quantidade = queryset.update(cadastro_revisado=True)

        self.message_user(
            request,
            f"{quantidade} cadastro(s) marcado(s) como revisado(s)."
        )

@admin.register(Torneio)
class TorneioAdmin(admin.ModelAdmin):
    list_display = ('nome', 'edicao', 'ano', 'tipo', 'disputa', 'status', 'ativo', 'total_rodadas')
    list_filter = ('tipo', 'disputa', 'status', 'ativo')
    search_fields = ('nome',)


@admin.register(CategoriaTorneio)
class CategoriaTorneioAdmin(admin.ModelAdmin):
    list_display = (
        'torneio',
        'categoria',
        'quantidade_jogadores',
        'classificados_finais',
        'promovidos',
        'rebaixados',
        'melhores_resultados',
        'max_jogos_por_rodada',
    )
    list_filter = ('categoria', 'torneio')
    actions = ['importar_jogadores_ativos', 'gerar_sorteio_championship']

    @admin.action(description='Gerar próximo sorteio da fase final')
    def gerar_sorteio_championship(self, request, queryset):
        from django.contrib import messages
        from .services.finais import gerar_proximo
        for categoria in queryset:
            if not request.user.has_perm('core.add_sorteiochampionship'):
                self.message_user(request, 'Sem permissão para gerar sorteios.', level=messages.ERROR)
                return
            try:
                sorteio = gerar_proximo(categoria)
                self.message_user(request, f'{sorteio}: rascunho gerado. Abra Sorteios do Championship para revisar e publicar.')
            except ValueError as exc:
                self.message_user(request, f'{categoria}: {exc}', level=messages.ERROR)

    # Mantém o campo legado no banco, mas usa uma única configuração no painel.
    exclude = ('rodadas_contabilizadas',)

    def save_model(self, request, obj, form, change):
        obj.rodadas_contabilizadas = obj.melhores_resultados
        super().save_model(request, obj, form, change)

    def importar_jogadores_ativos(self, request, queryset):
        total_criados = 0

        for categoria_torneio in queryset:
            jogadores = Jogador.objects.filter(
                ativo=True,
                categoria=categoria_torneio.categoria
            )

            for jogador in jogadores:
                inscricao, criado = InscricaoTorneio.objects.get_or_create(
                    jogador=jogador,
                    torneio=categoria_torneio.torneio,
                    categoria=categoria_torneio,
                    defaults={'ativo': True}
                )

                if criado:
                    total_criados += 1

            recalcular_ranking(
                categoria_torneio.torneio,
                categoria_torneio
            )

        self.message_user(
            request,
            f'{total_criados} jogadores ativos foram inscritos automaticamente.'
        )

    importar_jogadores_ativos.short_description = 'Importar jogadores ativos desta categoria'


@admin.register(InscricaoTorneio)
class InscricaoTorneioAdmin(admin.ModelAdmin):
    list_display = ('jogador', 'torneio', 'categoria', 'ativo')
    list_filter = ('ativo', 'categoria')
    search_fields = ('jogador__nome',)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)

        recalcular_ranking(
            obj.torneio,
            obj.categoria
        )


@admin.register(Jogo)
class JogoAdmin(admin.ModelAdmin):
    list_display = (
        'descricao_confronto',
        'tipo_jogo',
        'torneio',
        'categoria',
        'fase',
        'data_jogo',
        'rodada',
        'status',
        'status_ranking',
    )

    list_filter = (
        'tipo_jogo',
        'status',
        'torneio',
        'categoria',
        'rodada',
    )

    search_fields = (
        'participantes__jogador__nome',
        'torneio__nome',
    )

    list_per_page = 20
    ordering = ('-data_jogo', '-id')
    inlines = [ParticipanteInline, SetInline]
    actions = ['confirmar_central_admin', 'reparar_central_admin']

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not request.user.is_superuser:
            actions.pop('confirmar_central_admin', None)
            actions.pop('reparar_central_admin', None)
        return actions

    def has_change_permission(self, request, obj=None):
        if central_vinculado(obj):
            # A ficha do jogo da Central é somente leitura, inclusive para superusuários.
            # As duas ações explícitas de manutenção continuam disponíveis na listagem.
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if central_vinculado(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_inlines(self, request, obj=None):
        if central_vinculado(obj):
            return [ParticipanteCentralInline, SetCentralInline]
        return super().get_inlines(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if central_vinculado(obj):
            return tuple(f.name for f in obj._meta.fields) + ('origem_central',)
        return super().get_readonly_fields(request, obj)

    @admin.display(description='Origem da Central Championship')
    def origem_central(self, obj):
        p = CentralPartida.objects.filter(jogo_id=obj.pk).select_related(
            'rodada__torneio', 'categoria').first()
        if not p:
            return '—'
        return f'{p.rodada.torneio} · Categoria {p.categoria.categoria} · Rodada {p.rodada.numero} · Quadra {p.quadra}'

    def _acao_central(self, request, queryset, acao):
        if not request.user.is_superuser:
            raise PermissionDenied
        total = 0
        for jogo_id in queryset.values_list('pk', flat=True):
            try:
                operacao_admin(jogo_id, request.user, acao)
            except ValueError as exc:
                self.message_user(request, f'Jogo {jogo_id}: {exc}', level=messages.WARNING)
            else:
                total += 1
        if total:
            self.message_user(request, f'{total} jogo(s) da Central processado(s). Ranking recalculado.',
                              level=messages.SUCCESS)

    @admin.action(description='Confirmar resultados pendentes da Central (organização)', permissions=['change'])
    def confirmar_central_admin(self, request, queryset):
        self._acao_central(request, queryset, 'confirmar')

    @admin.action(description='Recuperar vínculos ausentes de jogos confirmados da Central', permissions=['change'])
    def reparar_central_admin(self, request, queryset):
        self._acao_central(request, queryset, 'reparar')

    def status_ranking(self, obj):
        if obj.status != 'CONFIRMADO':
            return 'Não confirmado'

        if obj.fase:
            return 'Fase final'

        if not obj.torneio or not obj.categoria:
            return 'Vínculo incompleto (Central)' if central_vinculado(obj) else 'Histórico'

        participantes = ParticipanteJogo.objects.filter(jogo=obj)
        jogadores_contabilizados = []

        for p in participantes:
            inscrito = InscricaoTorneio.objects.filter(
                torneio=obj.torneio,
                categoria=obj.categoria,
                jogador=p.jogador,
                ativo=True
            ).exists()

            if not inscrito:
                continue

            jogos_rodada = ParticipanteJogo.objects.filter(
                jogo__torneio=obj.torneio,
                jogo__categoria=obj.categoria,
                jogo__rodada=obj.rodada,
                jogo_id__lte=obj.pk,
                jogador=p.jogador
            )
            if obj.tipo_jogo == 'CHAMPIONSHIP_DUPLAS':
                jogos_rodada = jogos_rodada.filter(jogo__tipo_jogo='CHAMPIONSHIP_DUPLAS').filter(
                    Q(jogo__fase__isnull=True) | Q(jogo__fase='')).filter(
                    Q(jogo__status='CONFIRMADO') | Q(jogo__central_partida__isnull=False))
            else:
                jogos_rodada = jogos_rodada.filter(jogo__status='CONFIRMADO')
            posicao = jogos_rodada.values('jogo_id').distinct().count()

            if 0 < posicao <= obj.categoria.max_jogos_por_rodada:
                jogadores_contabilizados.append(p.jogador.id)

        if len(jogadores_contabilizados) == 0:
            return 'Não computado'

        total_participantes = participantes.count()

        if len(jogadores_contabilizados) < total_participantes:
            return 'Parcial'

        return 'Computado'

    status_ranking.short_description = 'Ranking'

    def save_model(self, request, obj, form, change):
        if change and central_vinculado(obj):
            raise PermissionDenied('Use as ações da Central; a ficha não pode ser editada.')
        super().save_model(request, obj, form, change)

        if obj.status == 'CONFIRMADO' and obj.torneio and obj.categoria:
            recalcular_ranking(obj.torneio, obj.categoria)

    def delete_model(self, request, obj):
        if central_vinculado(obj):
            raise PermissionDenied('Jogos da Central não podem ser excluídos pelo administrador.')
        torneio = obj.torneio
        categoria = obj.categoria

        super().delete_model(request, obj)

        if torneio and categoria:
            recalcular_ranking(torneio, categoria)

    def delete_queryset(self, request, queryset):
        if CentralPartida.objects.filter(jogo_id__in=queryset.values('pk')).exists():
            raise PermissionDenied('A seleção contém jogos da Central protegidos.')
        recalculos = []

        for obj in queryset:
            if obj.torneio and obj.categoria:
                recalculos.append((obj.torneio, obj.categoria))

        super().delete_queryset(request, queryset)

        for torneio, categoria in recalculos:
            recalcular_ranking(torneio, categoria)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        torneio_ativo = Torneio.objects.filter(
            ativo=True
        ).order_by(
            '-ano',
            '-edicao',
            '-id'
        ).first()

        if db_field.name == 'torneio':
            kwargs['queryset'] = Torneio.objects.filter(
                ativo=True
            ).order_by(
                '-ano',
                '-edicao',
                '-id'
            )

        elif db_field.name == 'categoria' and torneio_ativo:
            kwargs['queryset'] = CategoriaTorneio.objects.filter(
                torneio=torneio_ativo
            ).order_by('categoria')

        return super().formfield_for_foreignkey(
            db_field,
            request,
            **kwargs
        )


@admin.register(RankingJogador)
class RankingJogadorAdmin(admin.ModelAdmin):
    list_display = (
        'jogador',
        'categoria',
        'pontos',
        'vitorias',
        'derrotas',
        'aproveitamento',
        'posicao',
        'status_ranking',
    )

    list_filter = ('categoria', 'status_ranking')
    search_fields = ('jogador__nome',)


class CampeaoTorneioForm(forms.ModelForm):
    class Meta:
        model = CampeaoTorneio
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome in ('campeao_1', 'campeao_2', 'finalista_1', 'finalista_2'):
            self.fields[nome].required = False
            self.fields[nome].help_text = 'Nome histórico preservado. Ao selecionar um atleta novo, o nome é preenchido automaticamente.'

    def clean(self):
        dados = super().clean()
        nomes = ('campeao_1', 'campeao_2', 'finalista_1', 'finalista_2')
        usados = set()
        for nome in nomes:
            campo = nome + '_jogador'
            atleta = dados.get(campo)
            if atleta is None:
                if not self.instance.pk:
                    self.add_error(campo, 'Selecione o atleta cadastrado.')
                elif not dados.get(nome):
                    self.add_error(nome, 'Informe o nome histórico ou selecione um atleta.')
                continue
            if atleta.pk in usados:
                self.add_error(campo, 'Este atleta já foi selecionado na mesma final.')
                continue
            usados.add(atleta.pk)
            # Preserva o texto histórico quando a vinculação existente não muda.
            if getattr(self.instance, campo+'_id', None) != atleta.pk or not dados.get(nome):
                if len(atleta.nome) <= 100:
                    dados[nome] = atleta.nome
                elif not dados.get(nome) or len(dados[nome]) > 100:
                    self.add_error(nome, 'Informe um nome de exibição de até 100 caracteres.')
        edicao, categoria = dados.get('edicao'), dados.get('categoria')
        if edicao and categoria and (not self.instance.pk or (edicao, categoria) != (self.instance.edicao, self.instance.categoria)):
            if CampeaoTorneio.objects.filter(edicao=edicao, categoria=categoria).exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError('Já existe uma final desta edição e categoria. Edite o cadastro existente.')
        return dados


class VinculosCampeaoFilter(admin.SimpleListFilter):
    title = 'Vínculos com atletas'
    parameter_name = 'vinculos'

    def lookups(self, request, model_admin):
        return (('pendentes', 'Com pendências'), ('completos', 'Todos vinculados'))

    def queryset(self, request, queryset):
        from django.db.models import Q
        pendente = Q(campeao_1_jogador__isnull=True) | Q(campeao_2_jogador__isnull=True) | Q(finalista_1_jogador__isnull=True) | Q(finalista_2_jogador__isnull=True)
        if self.value() == 'pendentes':
            return queryset.filter(pendente)
        if self.value() == 'completos':
            return queryset.exclude(pendente)
        return queryset


@admin.register(CampeaoTorneio)
class CampeaoTorneioAdmin(admin.ModelAdmin):
    form = CampeaoTorneioForm
    autocomplete_fields = ('campeao_1_jogador', 'campeao_2_jogador', 'finalista_1_jogador', 'finalista_2_jogador')
    fields = (
        'categoria', 'edicao', 'data_final', 'contado_historico',
        ('campeao_1_jogador', 'campeao_1'), ('campeao_2_jogador', 'campeao_2'),
        ('finalista_1_jogador', 'finalista_1'), ('finalista_2_jogador', 'finalista_2'),
        'placar', 'observacoes',
    )
    list_display = ('categoria', 'edicao', 'data_final', 'campeao_1', 'campeao_2', 'placar', 'vinculos', 'contado_historico')
    list_filter = ('categoria', 'edicao', 'contado_historico', VinculosCampeaoFilter)
    search_fields = ('campeao_1', 'campeao_2', 'finalista_1', 'finalista_2',
                     'campeao_1_jogador__nome', 'campeao_2_jogador__nome',
                     'finalista_1_jogador__nome', 'finalista_2_jogador__nome')

    @admin.display(description='Atletas vinculados')
    def vinculos(self, obj):
        total = sum(bool(getattr(obj, campo+'_id')) for campo in self.autocomplete_fields)
        return f'{total}/4' + (' — revisar' if total < 4 else ' — completo')


@admin.register(ConfiguracaoHorarioQuadra)
class ConfiguracaoHorarioQuadraAdmin(admin.ModelAdmin):
    list_display = (
        'quadra',
        'dia_semana',
        'hora_inicio',
        'hora_fim',
        'ativo',
    )

    list_filter = ('quadra', 'dia_semana', 'ativo')
    ordering = ('quadra', 'dia_semana', 'hora_inicio')


@admin.register(ReservaQuadra)
class ReservaQuadraAdmin(admin.ModelAdmin):
    list_display = (
        'data',
        'horario',
        'reservado_por',
        'status',
        'checkin_realizado',
        'checkin_data_hora',
        'checkin_distancia_metros',
    )

    list_filter = (
        'data',
        'status',
        'checkin_realizado',
    )

    search_fields = (
        'reservado_por__nome',
        'jogadores',
    )

    readonly_fields = (
        'checkin_realizado',
        'checkin_data_hora',
        'checkin_latitude',
        'checkin_longitude',
        'checkin_distancia_metros',
        'criado_em',
    )


@admin.register(Quadra)
class QuadraAdmin(admin.ModelAdmin):
    list_display = ('nome', 'ativa')
    list_filter = ('ativa',)
    search_fields = ('nome',)


class ResultadoTorneioInline(admin.TabularInline):
    model = ResultadoTorneio
    extra = 1


@admin.register(RegistroTorneio)
class RegistroTorneioAdmin(admin.ModelAdmin):
    list_display = (
        'nome',
        'tipo',
        'data_inicio',
        'data_fim',
        'local',
        'total_inscritos',
        'total_jogos',
        'total_categorias',
        'ativo',
    )

    list_filter = (
        'tipo',
        'ativo',
        'data_inicio',
    )

    search_fields = (
        'nome',
        'local',
    )

    inlines = [ResultadoTorneioInline]


@admin.register(ResultadoTorneio)
class ResultadoTorneioAdmin(admin.ModelAdmin):
    list_display = (
        'torneio',
        'categoria',
        'campeao',
        'vice',
        'ordem',
    )

    list_filter = (
        'torneio',
        'categoria',
    )

    search_fields = (
        'torneio__nome',
        'categoria',
        'campeao',
        'vice',
    )


@admin.register(BannerSite)
class BannerSiteAdmin(admin.ModelAdmin):
    list_display = (
        'titulo',
        'pagina',
        'ativo',
        'ordem',
        'visualizacoes',
        'cliques',
        'criado_em',
    )

    list_filter = (
        'ativo',
        'pagina',
    )

    search_fields = (
        'titulo',
    )

    ordering = (
        'pagina',
        'ordem',
        '-criado_em',
    )

    readonly_fields = (
        'visualizacoes',
        'cliques',
        'criado_em',
    )

@admin.register(EventoCalendario)
class EventoCalendarioAdmin(admin.ModelAdmin):
    list_display = (
        'nome',
        'tipo_evento',
        'data_inicio',
        'hora_inicio',
        'data_fim',
        'status',
        'ativo',
        'destaque',
    )

    list_filter = (
        'tipo_evento',
        'status',
        'ativo',
        'destaque',
        'data_inicio',
    )

    search_fields = (
        'nome',
        'subtitulo',
        'categorias',
        'local',
        'endereco',
    )

    ordering = (
        'data_inicio',
    )

    fieldsets = (
        (
            '🏆 Informações Gerais',
            {
                'fields': (
                    'nome',
                    'subtitulo',
                    'tipo_evento',
                    'descricao',
                    'categorias',
                )
            }
        ),
        (
            '📍 Local',
            {
                'fields': (
                    'local',
                    'endereco',
                )
            }
        ),
        (
            '📅 Datas',
            {
                'fields': (
                    'data_abertura_inscricoes',
                    'data_fechamento_inscricoes',
                    'data_inicio',
                    'hora_inicio',
                    'data_fim',
                )
            }
        ),
        (
            '📝 Inscrições',
            {
                'fields': (
                    'valor_inscricao',
                    'limite_vagas',
                    'link_inscricao',
                )
            }
        ),
        (
            '🖼️ Imagens e Arquivos',
            {
                'fields': (
                    'banner',
                    'logo',
                    'regulamento',
                )
            }
        ),
        (
            '⚙️ Configurações',
            {
                'fields': (
                    'status',
                    'ativo',
                    'destaque',
                    'cor_evento',
                )
            }
        ),
    )

@admin.register(Notificacao)
class NotificacaoAdmin(admin.ModelAdmin):
    list_display = (
        'jogador',
        'titulo',
        'lida',
        'criada_em',
    )

    list_filter = (
        'lida',
        'criada_em',
    )

    search_fields = (
        'jogador__nome',
        'titulo',
        'mensagem',
    )

    ordering = (
        '-criada_em',
    )

# CHAMPIONSHIP_ETAPA1_2027

from . import admin_finais  # Registro administrativo dos sorteios

# CHAMPIONSHIP_ETAPA2_2027
