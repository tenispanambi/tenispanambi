from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class CentralRodada(models.Model):
    torneio = models.ForeignKey("core.Torneio", on_delete=models.PROTECT, related_name="rodadas_central")
    numero = models.PositiveIntegerField()
    data = models.DateField(default=timezone.localdate)
    abriu_em = models.DateTimeField(default=timezone.now)
    fechou_em = models.DateTimeField(null=True, blank=True)
    ultima_ordem = models.PositiveIntegerField(default=0)
    despacho_ativo = models.BooleanField(default=False)
    modo_oficial = models.BooleanField(default=False)
    aberta_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    fechada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["torneio", "numero", "modo_oficial"], name="central_rodada_numero_modo"),
            models.UniqueConstraint(fields=["torneio"], condition=Q(fechou_em__isnull=True), name="central_rodada_aberta_unica"),
        ]
        ordering = ["-numero"]

    def __str__(self):
        return f"{self.torneio} · Rodada {self.numero}"


class CentralPresenca(models.Model):
    rodada = models.ForeignKey(CentralRodada, on_delete=models.PROTECT, related_name="presencas")
    inscricao = models.ForeignKey("core.InscricaoTorneio", on_delete=models.PROTECT, related_name="+")
    jogador = models.ForeignKey("core.Jogador", on_delete=models.PROTECT, related_name="+")
    categoria = models.ForeignKey("core.CategoriaTorneio", on_delete=models.PROTECT, related_name="+")
    ordem_entrada = models.PositiveIntegerField()
    ordem_fila = models.PositiveIntegerField()
    entrou_em = models.DateTimeField(default=timezone.now)
    fila_desde = models.DateTimeField(default=timezone.now)
    saiu_em = models.DateTimeField(null=True, blank=True)
    entrou_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    saiu_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    motivo_saida = models.CharField(max_length=20, blank=True, choices=[("CHECKOUT", "Check-out"), ("ENCERRAMENTO", "Encerramento da rodada")])

    class Meta:
        ordering = ["ordem_fila", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["rodada", "ordem_entrada"], name="central_presenca_entrada_unica"),
            models.UniqueConstraint(fields=["rodada", "jogador"], condition=Q(saiu_em__isnull=True), name="central_presenca_ativa_unica"),
        ]

    def __str__(self):
        return f"{self.jogador} · {self.rodada}"


class CentralMovimento(models.Model):
    rodada = models.ForeignKey(CentralRodada, on_delete=models.PROTECT, related_name="movimentos")
    presenca = models.ForeignKey(CentralPresenca, on_delete=models.PROTECT, related_name="movimentos")
    tipo = models.CharField(max_length=20, choices=[("CHECKIN", "Check-in"), ("CHECKOUT", "Check-out"), ("ENCERRAMENTO", "Encerramento"), ("CHAMADA", "Chamado à quadra"), ("RETORNO", "Retorno à fila")])
    quando = models.DateTimeField(default=timezone.now)
    ordem = models.PositiveIntegerField()
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-quando", "-pk"]


class CentralPartida(models.Model):
    rodada = models.ForeignKey(CentralRodada, on_delete=models.PROTECT, related_name="partidas")
    categoria = models.ForeignKey("core.CategoriaTorneio", on_delete=models.PROTECT)
    quadra = models.PositiveSmallIntegerField(choices=[(1, "Quadra 01"), (2, "Quadra 02")])
    iniciou_em = models.DateTimeField(default=timezone.now)
    terminou_em = models.DateTimeField(null=True, blank=True)
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    finalizada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    simulacao = models.BooleanField(default=True)
    jogo = models.OneToOneField("core.Jogo", on_delete=models.PROTECT, null=True, blank=True, related_name="central_partida")
    lancador = models.ForeignKey("core.Jogador", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    lancado_em = models.DateTimeField(null=True, blank=True)
    respondido_por = models.ForeignKey("core.Jogador", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    respondido_em = models.DateTimeField(null=True, blank=True)
    historico_resultados = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["quadra"], condition=Q(terminou_em__isnull=True), name="central_quadra_ocupada_unica"),
            models.CheckConstraint(condition=Q(quadra__in=[1, 2]), name="central_quadra_valida"),
        ]
        ordering = ["-iniciou_em", "-pk"]


class CentralPartidaAtleta(models.Model):
    partida = models.ForeignKey(CentralPartida, on_delete=models.PROTECT, related_name="atletas")
    presenca = models.ForeignKey(CentralPresenca, on_delete=models.PROTECT, related_name="participacoes_central")
    jogador = models.ForeignKey("core.Jogador", on_delete=models.PROTECT, related_name="+")
    lado = models.CharField(max_length=1, choices=[("A", "A"), ("B", "B")])
    ordem_anterior = models.PositiveIntegerField()
    em_quadra = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["partida", "jogador"], name="central_atleta_partida_unico"),
            models.UniqueConstraint(fields=["jogador"], condition=Q(em_quadra=True), name="central_atleta_em_quadra_unico"),
        ]
        ordering = ["lado", "ordem_anterior"]
