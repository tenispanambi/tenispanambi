from django.urls import path, reverse_lazy
from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from .central_views import painel, permitido


class CentralLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not permitido(user):
            raise ValidationError("Essa conta não tem acesso à central.", code="sem_permissao")


class CentralLoginView(LoginView):
    template_name = "central/login.html"
    authentication_form = CentralLoginForm

    def get_success_url(self):
        return reverse_lazy("central_painel")


urlpatterns = [
    path("", painel, name="central_painel"),
    path("login/", CentralLoginView.as_view(), name="central_login"),
    path("sair/", LogoutView.as_view(next_page=reverse_lazy("central_login")), name="central_logout"),
]

# CENTRAL_CHAMPIONSHIP_ETAPA4
from .central_publico import ao_vivo, ao_vivo_dados
urlpatterns += [path('ao-vivo/', ao_vivo, name='central_ao_vivo'), path('ao-vivo/dados/', ao_vivo_dados, name='central_ao_vivo_dados')]
