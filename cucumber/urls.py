"""Which page answers which web address."""

from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path, register_converter

from cucumber.accounts import views as accounts
from cucumber.accounts.forms import LoginForm
from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.batches import container_views as containers
from cucumber.batches import count_views as counts
from cucumber.batches import (
    dashboard_views,
    due_views,
    line_views,
    media_results,
    metrics_views,
)
from cucumber.batches import fix_views as fixes
from cucumber.batches import move_views as moves
from cucumber.batches import review_views as reviews
from cucumber.batches import subculture_views as subcultures
from cucumber.batches import views as batches
from cucumber.core.views import health, practice
from cucumber.media import views as media
from cucumber.plants import views as plants
from cucumber.plants.converters import MoveConverter
from cucumber.references import views as references
from cucumber.references.fixed import Action
from cucumber.reservations import views as reservations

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
    # U5.7: reservations.
    path(
        "plants/<int:plant_id>/reserve/",
        reservations.plant_reserve,
        name="plant_reserve",
    ),
    path("reservations/", reservations.index, name="reservations"),
    path(
        "reservations/<int:reservation_id>/release/",
        reservations.reservation_release,
        name="reservation_release",
    ),
    # U1.2: one confirm page per move.
    path("plants/<int:plant_id>/<move:move>/", plants.plant_move, name="plant_move"),
    # U1.3: batches.
    path("plants/<int:plant_id>/batches/new/", batches.batch_start, name="batch_start"),
    path("batches/empty/", batches.empty_batches, name="empty_batches"),
    # U1.7: before batches/<int:batch_id>/, as batches/empty/ is (A-N4).
    path("batches/count/", counts.collection_count, name="count_sheet"),
    # U2.2: before batches/<int:batch_id>/ too.
    path("batches/due/", due_views.subculture_due, name="subculture_due"),
    path("batches/<int:batch_id>/", batches.batch, name="batch"),
    path("batches/<int:batch_id>/line/", line_views.line, name="batch_line"),
    path("batches/<int:batch_id>/split/", batches.batch_split, name="batch_split"),
    # U1.4a: one view per matrix row, one path per action.
    *(
        path(
            f"batches/<int:batch_id>/{action.value}/",
            view,
            {"action": action.value},
            name=f"batch_{action.value}",
        )
        for action, view in [
            (Action.COUNT, batches.batch_log_work),
            (Action.CONTAMINATION, batches.batch_log_work),
            (Action.OUT, batches.batch_log_work),
            (Action.SALE, batches.batch_log_work),
            (Action.LOSS, batches.batch_loss),
        ]
    ),
    # U1.5: subculture, quarantine and release.
    path(
        "batches/<int:batch_id>/subculture/",
        subcultures.batch_subculture,
        name="batch_subculture",
    ),
    path(
        "batches/<int:batch_id>/quarantine/",
        subcultures.batch_quarantine,
        name="batch_quarantine",
    ),
    path(
        "batches/<int:batch_id>/release/",
        subcultures.batch_release,
        name="batch_release",
    ),
    # U1.6: change stage and transfer.
    path(
        "batches/<int:batch_id>/stage/",
        moves.batch_stage_change,
        name="batch_stage_change",
    ),
    path(
        "batches/<int:batch_id>/transfer/", moves.batch_transfer, name="batch_transfer"
    ),
    path(
        "batches/<int:batch_id>/container/",
        containers.batch_container,
        name="batch_container",
    ),
    path("batches/<int:batch_id>/close/", batches.batch_close, name="batch_close"),
    path("batches/<int:batch_id>/reopen/", batches.batch_reopen, name="batch_reopen"),
    path("events/<int:event_id>/", fixes.event, name="event"),
    path("events/<int:event_id>/void/", fixes.event_void, name="event_void"),
    path("events/<int:event_id>/correct/", fixes.event_correct, name="event_correct"),
    # U1.8: the review queue and the event page's mark.
    path("events/<int:event_id>/review/", fixes.event_review, name="event_review"),
    path("review/", reviews.review_queue, name="review_queue"),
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
        "lists/<str:list_name>/<str:code>/days/",
        references.list_item_days,
        name="list_item_days",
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
    # U3.4a §5: media recipes. `new/` before `<code>/`, so it is not a code.
    path("media/", media.index, name="media"),
    path("media/new/", media.medium_new, name="medium_new"),
    path("media/<str:code>/", media.medium, name="medium"),
    path(
        "media/<str:code>/v/<int:version_no>/",
        media.medium_version,
        name="medium_version",
    ),
    path("media/<str:code>/compare/", media.medium_compare, name="medium_compare"),
    path("media/<str:code>/edit/", media.medium_edit, name="medium_edit"),
    # U3.4b §5: comments, and the results (in `batches`, design F15).
    path("media/<str:code>/comments/", media.medium_comments, name="medium_comments"),
    path(
        "media/<str:code>/comments/new/",
        media.medium_comment_new,
        name="medium_comment_new",
    ),
    path(
        "media/<str:code>/results/",
        media_results.medium_results,
        name="medium_results",
    ),
    path(
        "media/<str:code>/results/batches/",
        media_results.medium_results_batches,
        name="medium_results_batches",
    ),
    # U5.1a §5: Metrics.
    path("metrics/", metrics_views.metrics, name="metrics"),
    path("metrics/batches/", metrics_views.metrics_batches, name="metrics_batches"),
    path("metrics/now/", dashboard_views.metrics_now, name="metrics_now"),
]
