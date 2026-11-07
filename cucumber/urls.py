"""Which page answers which web address."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path, register_converter

from cucumber.accounts import views as accounts
from cucumber.accounts.forms import LoginForm
from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.core.views import health, practice
from cucumber.plants import views as plants
from cucumber.plants.converters import MoveConverter
from cucumber.references import views as references

register_converter(MoveConverter, "move")

# Shows the "Practice data" banner on staging, as every page does (U0.4a AC9).
handler500 = "cucumber.core.views.server_error"
# The 403 page, on the base page (U0.6 design §3.2).
handler403 = "cucumber.core.views.permission_denied"

urlpatterns = [
    path("", accounts.home, name="home"),
    path("health/", health, name="health"),
    path(
        "accounts/login/",
        LoginView.as_view(authentication_form=LoginForm),
        name="login",
    ),
    path(
        "accounts/logout/",
        allowed_for(Permission.OWN_ACCOUNT)(LogoutView.as_view()),
        name="logout",
    ),
    path("accounts/password/", accounts.password, name="password"),
    path("account/", accounts.account, name="account"),
    path("practice/", practice, name="practice"),
    path("admin/", accounts.admin_home, name="admin_home"),
    # U1.1: the plant registry.
    path("plants/", plants.plants, name="plants"),
    path("plants/new/", plants.plant_new, name="plant_new"),
    path("plants/<int:plant_id>/", plants.plant, name="plant"),
    path("plants/<int:plant_id>/edit/", plants.plant_edit, name="plant_edit"),
    # U1.2: one confirm page per move.
    path("plants/<int:plant_id>/<move:move>/", plants.plant_move, name="plant_move"),
    path("staff/", accounts.staff_list, name="staff"),
    path("staff/new/", accounts.staff_new, name="staff_new"),
    path("staff/<int:account_id>/", accounts.staff_detail, name="staff_detail"),
    path(
        "staff/<int:account_id>/deactivate/",
        accounts.staff_deactivate,
        name="staff_deactivate",
    ),
    path(
        "staff/<int:account_id>/reactivate/",
        accounts.staff_reactivate,
        name="staff_reactivate",
    ),
    path(
        "staff/<int:account_id>/new-password/",
        accounts.staff_new_password,
        name="staff_new_password",
    ),
    path("staff/<int:account_id>/role/", accounts.staff_role, name="staff_role"),
    path("staff/<int:account_id>/unlock/", accounts.staff_unlock, name="staff_unlock"),
    # U0.10b §4: the reference lists, Admin only.
    path("lists/", references.lists, name="lists"),
    path(
        "lists/<str:list_name>/new-item/",
        references.list_item_new,
        name="list_item_new",
    ),
    path("lists/<str:list_name>/<str:code>/", references.list_item, name="list_item"),
    path(
        "lists/<str:list_name>/<str:code>/label/",
        references.list_item_label,
        name="list_item_label",
    ),
    path(
        "lists/<str:list_name>/<str:code>/off/",
        references.list_item_off,
        name="list_item_off",
    ),
    path(
        "lists/<str:list_name>/<str:code>/on/",
        references.list_item_on,
        name="list_item_on",
    ),
]
