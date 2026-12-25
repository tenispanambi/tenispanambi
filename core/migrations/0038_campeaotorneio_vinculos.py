from collections import defaultdict, Counter
import unicodedata
from django.db import migrations, models
import django.db.models.deletion

CAMPOS = ('campeao_1', 'campeao_2', 'finalista_1', 'finalista_2')


def normalizar(nome):
    nome = unicodedata.normalize('NFKD', (nome or '').casefold())
    return ' '.join(''.join(c for c in nome if not unicodedata.combining(c)).split())


def vincular_historico(apps, schema_editor):
    Jogador = apps.get_model('core', 'Jogador')
    Campeao = apps.get_model('core', 'CampeaoTorneio')
    alias = schema_editor.connection.alias
    by_name = defaultdict(list)
    for pk, nome in Jogador.objects.using(alias).values_list('pk', 'nome'):
        chave = normalizar(nome)
        if chave:
            by_name[chave].append(pk)
    for r in Campeao.objects.using(alias).all().iterator():
        # Toda final que existia na implantação pertence à base manual antiga.
        changes = {'contado_historico': True}
        candidates = {}
        for campo in CAMPOS:
            matches = by_name.get(normalizar(getattr(r, campo)), [])
            if len(matches) == 1:
                candidates[campo] = matches[0]
        repetidos = Counter(candidates.values())
        for campo, jogador_id in candidates.items():
            if repetidos[jogador_id] == 1:
                changes[campo+'_jogador_id'] = jogador_id
        Campeao.objects.using(alias).filter(pk=r.pk).update(**changes)


class Migration(migrations.Migration):
    dependencies = [('core', '0037_eventocalendario_hora_inicio')]
    operations = [
        *[
            migrations.AddField(
                model_name='campeaotorneio', name=campo+'_jogador',
                field=models.ForeignKey(
                    to='core.jogador', on_delete=django.db.models.deletion.SET_NULL,
                    null=True, blank=True, related_name='+', verbose_name=rotulo,
                ),
            )
            for campo, rotulo in (
                ('campeao_1', 'Campeão 1 (atleta)'),
                ('campeao_2', 'Campeão 2 (atleta)'),
                ('finalista_1', 'Vice 1 (atleta)'),
                ('finalista_2', 'Vice 2 (atleta)'),
            )
        ],
        migrations.AddField(
            model_name='campeaotorneio', name='contado_historico',
            field=models.BooleanField(default=False, verbose_name='Incluído na base histórica manual',
                help_text='Marque para uma final antiga já representada nos totais manuais dos jogadores. Para novas finais, mantenha desmarcado.'),
        ),
        migrations.RunPython(vincular_historico, migrations.RunPython.noop),
    ]
