from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError

from .models import CategoriaTorneio, Jogador, SorteioChampionship
from .services import finais

CAMPOS = tuple('atleta_%s' % i for i in range(1, 9))
ROTULOS = (
    'Jogo 1 - dupla A, atleta 1', 'Jogo 1 - dupla A, atleta 2',
    'Jogo 1 - dupla B, atleta 1', 'Jogo 1 - dupla B, atleta 2',
    'Jogo 2 - dupla A, atleta 1', 'Jogo 2 - dupla A, atleta 2',
    'Jogo 2 - dupla B, atleta 1', 'Jogo 2 - dupla B, atleta 2',
)


def _campo(i):
    return forms.ModelChoiceField(label=ROTULOS[i], queryset=Jogador.objects.none(), required=False)


class SorteioForm(forms.ModelForm):
    atleta_1 = _campo(0)
    atleta_2 = _campo(1)
    atleta_3 = _campo(2)
    atleta_4 = _campo(3)
    atleta_5 = _campo(4)
    atleta_6 = _campo(5)
    atleta_7 = _campo(6)
    atleta_8 = _campo(7)

    class Meta:
        model = SorteioChampionship
        fields = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        s = self.instance
        if not s.pk:
            return
        ids = [a for confronto in s.confrontos for dupla in confronto for a in dupla]
        qs = Jogador.objects.filter(pk__in=s.atletas).order_by('nome')
        for i, campo in enumerate(CAMPOS):
            if campo not in self.fields:
                continue
            self.fields[campo].queryset = qs
            if i < len(ids):
                self.initial[campo] = ids[i]
                self.fields[campo].required = True
            else:
                self.fields[campo].widget = forms.HiddenInput()

    def clean(self):
        cleaned = super().clean()
        s = self.instance
        CategoriaTorneio.objects.select_for_update().get(pk=s.categoria_id)
        atual = SorteioChampionship.objects.select_for_update().get(pk=s.pk)
        if atual.publicado:
            raise ValidationError('O sorteio já foi publicado.')
        if list(atual.atletas) != list(s.atletas) or atual.confrontos != s.confrontos:
            raise ValidationError('O sorteio foi alterado; abra-o novamente.')
        if self.errors:
            return cleaned
        selecionados = [cleaned.get(campo) for campo in CAMPOS[:len(s.atletas)]]
        if any(j is None for j in selecionados):
            raise ValidationError('Escolha todos os atletas.')
        ids = [j.pk for j in selecionados]
        confrontos = [[ids[i:i+2], ids[i+2:i+4]] for i in range(0, len(ids), 4)]
        try:
            finais.validar(confrontos, s.atletas, s.duplas_proibidas, s.dupla_direta, s.fase)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self.instance.confrontos = confrontos
        return cleaned


@admin.register(SorteioChampionship)
class SorteioChampionshipAdmin(admin.ModelAdmin):
    form = SorteioForm
    list_display = ('categoria', 'fase', 'publicado', 'resumo', 'criado_em')
    list_filter = ('publicado', 'fase', 'categoria__torneio')
    readonly_fields = ('categoria', 'fase', 'publicado', 'resumo', 'regras')
    actions = ('refazer_sorteios', 'publicar_sorteios')
    ordering = ('-criado_em',)

    def get_fields(self, request, obj=None):
        base = list(self.readonly_fields)
        return base if obj is None or obj.publicado else base + list(CAMPOS)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        if obj is not None and obj.publicado:
            return False
        return super().has_change_permission(request, obj)

    @admin.display(description='Confrontos')
    def resumo(self, obj):
        ids = [a for c in obj.confrontos for d in c for a in d]
        nomes = dict(Jogador.objects.filter(pk__in=ids).values_list('pk', 'nome'))
        return ' | '.join(' / '.join(nomes.get(a, f'ID {a}') for a in c[0]) + ' × ' +
            ' / '.join(nomes.get(a, f'ID {a}') for a in c[1]) for c in obj.confrontos)

    @admin.display(description='Regra da fase')
    def regras(self, obj):
        if obj.fase == 'FINAL' and obj.dupla_direta:
            return 'Dupla dos 1º e 2º colocados contra a vencedora da semifinal.'
        if obj.duplas_proibidas:
            return 'Novo sorteio obrigatório: os parceiros vencedores da fase anterior não podem repetir a dupla.'
        return 'Sorteio livre entre os classificados desta fase.'

    @admin.action(description='Refazer sorteio (somente rascunhos)')
    def refazer_sorteios(self, request, queryset):
        for s in queryset:
            try:
                finais.refazer(s)
                self.message_user(request, f'{s}: sorteio refeito.')
            except ValueError as exc:
                self.message_user(request, f'{s}: {exc}', level=messages.ERROR)

    @admin.action(description='Publicar e liberar os confrontos')
    def publicar_sorteios(self, request, queryset):
        for s in queryset:
            try:
                finais.publicar(s)
                self.message_user(request, f'{s}: sorteio publicado.')
            except ValueError as exc:
                self.message_user(request, f'{s}: {exc}', level=messages.ERROR)
