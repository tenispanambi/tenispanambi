from getpass import getpass
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Cria um usuário novo, sem acesso administrativo, para a central."

    def add_arguments(self, parser):
        parser.add_argument("--usuario", default="central_championship")

    def handle(self, *args, **options):
        nome = options["usuario"]
        User = get_user_model()
        if User.objects.filter(username__iexact=nome).exists():
            raise CommandError("Usuário já existe. Não alteramos nem vinculamos contas existentes.")
        senha = getpass("Senha do operador: ")
        if not senha or senha != getpass("Confirme a senha: "):
            raise CommandError("Senhas vazias ou diferentes.")
        user = User(username=nome, is_staff=False, is_superuser=False, is_active=True)
        try:
            user.full_clean(exclude=["password"])
            password_validation.validate_password(senha, user)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages))
        with transaction.atomic():
            grupo, _ = Group.objects.get_or_create(name="Central Championship")
            user.set_password(senha)
            user.save()
            user.groups.add(grupo)
        self.stdout.write(self.style.SUCCESS(f"Usuário {nome} criado, sem acesso ao admin."))
