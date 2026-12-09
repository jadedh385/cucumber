"""The media pages (U3.4a design §5, §5.2). Thin: read, call one service, shape
the answer. The rules are in `services.py` and the readers in `reading.py`.

A refusal shows under its field; htmx gets the form alone (422), a plain post
the whole page (200), as `references/views.py` does. Every page is never cached.
"""

from dataclasses import replace

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import (
    require_http_methods,
    require_POST,
    require_safe,
)

from cucumber.accounts.permissions import Permission, allowed_for
from cucumber.accounts.views import signed_in_user
from cucumber.core.dates import bangkok_today, day_words
from cucumber.core.refusals import Refused
from cucumber.core.requests import is_htmx, redirect_to
from cucumber.media import forms, pages
from cucumber.media.comments import (
    COMMENT_MAX,
    COMMENTS_ON_MEDIUM,
    comments_of,
    post_comment,
)
from cucumber.media.reading import (
    Version,
    compare,
    current_recipe,
    media_overview,
    recipe_of,
    versions_of,
)
from cucumber.media.services import earliest_in_use, save_version
from cucumber.references.forms import AddItemForm
from cucumber.references.lists import ListName
from cucumber.references.reading import Item, item
from cucumber.references.services import add_item, add_named

MEDIA_LIST = "media/index.html"
NEW_PAGE = "media/medium_new.html"
MEDIUM_PAGE = "media/medium.html"
VERSION_PAGE = "media/version.html"
COMPARE_PAGE = "media/compare.html"
EDIT_PAGE = "media/edit.html"
EDIT_FORM = "media/_edit_form.html"
COMMENTS_PAGE_TEMPLATE = "media/comments.html"
COMMENTS_SECTION = "media/_comments.html"
ADDS = {
    forms.ADD_COMPONENT: (ListName.MEDIA_COMPONENTS, "new_component"),
    forms.ADD_UNIT: (ListName.MEDIA_UNITS, "new_unit"),
}


def medium_or_404(code: str) -> Item:
    found = item(ListName.MEDIA_CODES, code)
    if found is None:
        raise Http404
    return found


def compare_url(code: str, old: int, new: int) -> str:
    return f"{reverse('medium_compare', args=[code])}?a={old}&b={new}"


def version_number(text: str) -> int:
    """A version number from the address or query; anything else is the 404 page."""
    if not (text.isascii() and text.isdigit() and len(text) <= 18):
        raise Http404
    return int(text)


# ------------------------------------------------------------ the pages


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    """`/media/`: every code, its state and current version (AC1)."""
    media = media_overview()
    links = {each.code: reverse("medium", args=[each.code]) for each in media}
    return render(request, MEDIA_LIST, {"rows": pages.overview_rows(media, links)})


@allowed_for(Permission.EDIT_MEDIA)
@never_cache
@require_http_methods(["GET", "POST"])
def medium_new(request: HttpRequest) -> HttpResponse:
    """`/media/new/`: a new medium's code and label (D-36)."""
    form = AddItemForm(
        ListName.MEDIA_CODES, request.POST if request.method == "POST" else None
    )
    if request.method == "POST" and form.is_valid():
        try:
            added = add_item(
                signed_in_user(request),
                ListName.MEDIA_CODES,
                form.cleaned_data["code"],
                form.cleaned_data["label"],
            )
        except Refused as refusal:
            form.add_error(
                AddItemForm.REFUSAL_FIELDS.get(refusal.rule) or None, refusal.message
            )
        else:
            messages.success(request, _("Saved."))
            return redirect_to(request, reverse("medium", args=[added.code]))
    return render(request, NEW_PAGE, {"form": form})


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/`: the current recipe, the newest comments, the versions,
    and the change and results links."""
    return render(request, MEDIUM_PAGE, medium_context(medium_or_404(code)))


def medium_context(found: Item) -> dict[str, object]:
    code = found.code
    current = current_recipe(code)
    latest = current.version_no if current else 0
    versions = versions_of(code)
    hrefs = {
        each.version_no: (
            reverse("medium_version", args=[code, each.version_no]),
            compare_url(code, each.version_no, latest),
        )
        for each in versions
    }
    return {
        "medium": found,
        "current": current,
        "rows": pages.recipe_rows(current) if current else (),
        "current_saved": pages.saved_text(current.saved_at) if current else "",
        "current_since": day_words(current.in_use_from) if current else "",
        "versions": pages.version_rows(versions, hrefs),
    } | comments_context(code)


def comments_context(code: str) -> dict[str, object]:
    """The comments section of the medium page: the newest, and how many."""
    first = comments_of(code)
    total = first.paginator.count
    return {
        "comments": pages.comment_rows(first.object_list[:COMMENTS_ON_MEDIUM]),
        "comment_max": COMMENT_MAX,
        "comment_total": total,
        "more_comments": total > COMMENTS_ON_MEDIUM,
    }


# ------------------------------------------------------------ comments


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium_comments(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/comments/?page=`: every comment, newest first (AC12)."""
    found = medium_or_404(code)
    page = comments_of(code, page=request.GET.get("page", 1))
    return render(
        request,
        COMMENTS_PAGE_TEMPLATE,
        {"medium": found, "page": page, "comments": pages.comment_rows(page)},
    )


@allowed_for(Permission.EDIT_MEDIA)
@never_cache
@require_POST
def medium_comment_new(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/comments/new/`: post one comment (AC11). htmx swaps the
    comments section; a plain post returns to the medium page."""
    found = medium_or_404(code)
    body = request.POST.get("body", "")
    try:
        post_comment(signed_in_user(request), found.code, body)
    except Refused as refusal:
        shown = {"comment_body": body, "comment_error": refusal.message}
        if is_htmx(request):
            context = {"medium": found} | comments_context(found.code) | shown
            return render(request, COMMENTS_SECTION, context, status=422)
        return render(request, MEDIUM_PAGE, medium_context(found) | shown)
    if is_htmx(request):
        context = {"medium": found} | comments_context(found.code)
        return render(request, COMMENTS_SECTION, context)
    return redirect_to(request, reverse("medium", args=[found.code]))


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium_version(request: HttpRequest, code: str, version_no: int) -> HttpResponse:
    """`/media/<code>/v/<n>/`: one old version, read only (AC3)."""
    found = medium_or_404(code)
    version = recipe_of(code, version_no)
    current = current_recipe(code)
    if version is None or current is None:
        raise Http404
    compare_href = compare_url(code, version_no, current.version_no)
    return render(
        request,
        VERSION_PAGE,
        {
            "medium": found,
            "version": version,
            "rows": pages.recipe_rows(version),
            "saved": pages.saved_text(version.saved_at),
            "compare_href": compare_href,
        },
    )


@allowed_for(Permission.VIEW_MEDIA)
@never_cache
@require_safe
def medium_compare(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/compare/?a=2&b=3`: what changed between two versions (AC3)."""
    found = medium_or_404(code)
    old = recipe_of(code, version_number(request.GET.get("a", "")))
    new = recipe_of(code, version_number(request.GET.get("b", "")))
    if old is None or new is None:
        raise Http404
    changes = compare(old, new)
    return render(
        request,
        COMPARE_PAGE,
        {
            "medium": found,
            "old": old,
            "new": new,
            "changes": pages.change_rows(changes),
            "details": pages.detail_rows(old, new, changes),
        },
    )


# ------------------------------------------------------------ the edit page


@allowed_for(Permission.EDIT_MEDIA)
@never_cache
@require_http_methods(["GET", "POST"])
def medium_edit(request: HttpRequest, code: str) -> HttpResponse:
    """`/media/<code>/edit/`: the one edit form (F9)."""
    found = medium_or_404(code)
    if request.method == "GET":
        return render_edit(request, found, forms.from_version(current_recipe(code)))
    posted = forms.read(request.POST)
    if posted.button == forms.SAVE:
        return save_or_refuse(request, found, posted)
    if posted.button in ADDS:
        return add_or_refuse(request, found, posted)
    return render_edit(request, found, posted)  # "Add 3 more rows" and nothing else


def save_or_refuse(
    request: HttpRequest, found: Item, posted: forms.Posted
) -> HttpResponse:
    try:
        save_version(
            signed_in_user(request),
            found.code,
            posted.recipe(),
            reason=posted.reason,
            based_on=posted.based_on,
            in_use_from=posted.in_use_from,
        )
    except Refused as refusal:
        field = forms.REFUSAL_FIELDS.get(refusal.rule, "")
        return render_edit(
            request,
            found,
            posted,
            errors={field: refusal.message} if field else {},
            top=() if field else (top_message(posted, refusal),),
            newest=refusal.rule == "recipe_changed_meanwhile",
            failed=True,
        )
    messages.success(request, _("Saved."))
    return redirect_to(request, reverse("medium", args=[found.code]))


def top_message(posted: forms.Posted, refusal: Refused) -> str:
    """The message shown on top, naming the row it is about."""
    if refusal.row is None:
        return refusal.message
    return _("Row %(n)s: %(message)s") % {
        "n": posted.row_number(refusal.row),
        "message": refusal.message,
    }


def add_or_refuse(
    request: HttpRequest, found: Item, posted: forms.Posted
) -> HttpResponse:
    """Add a component or unit by name. The page keeps the recipe as typed (F9)."""
    name, field = ADDS[posted.button]
    typed = posted.new_component if field == "new_component" else posted.new_unit
    try:
        add_named(signed_in_user(request), name, typed)
    except Refused as refusal:
        if refusal.rule != f"{name.value}_label_unique":  # taken: already there
            return render_edit(
                request,
                found,
                posted,
                errors={field: refusal.message},
                failed=True,
            )
    return render_edit(request, found, with_new_name(posted, field, ""))


def with_new_name(posted: forms.Posted, field: str, text: str) -> forms.Posted:
    """The posted recipe with one new name left as `text`."""
    if field == "new_component":
        return replace(posted, new_component=text)
    return replace(posted, new_unit=text)


def in_use_field(current: Version, posted: forms.Posted) -> dict[str, str]:
    """The date field of a later version: today unless typed, and its limits."""
    today = bangkok_today()
    earliest = earliest_in_use(today, current.in_use_from)
    return {
        "default": today.isoformat(),
        "value": posted.in_use_from or today.isoformat(),
        "min": earliest.isoformat(),
        "max": today.isoformat(),
        "earliest": day_words(earliest),
    }


def render_edit(
    request: HttpRequest,
    found: Item,
    posted: forms.Posted,
    *,
    errors: dict[str, str] | None = None,
    top: tuple[str, ...] = (),
    newest: bool = False,
    failed: bool = False,
) -> HttpResponse:
    """The edit page, or its form alone for htmx; 422 when a save was refused."""
    current = current_recipe(found.code)
    context = {
        "medium": found,
        "posted": posted,
        "rows": pages.edit_rows(posted),
        "errors": errors or {},
        "top_errors": top,
        "latest_url": (
            reverse("medium_version", args=[found.code, current.version_no])
            if newest and current
            else ""
        ),
        "current_version": current.version_no if current else None,
        "in_use": in_use_field(current, posted) if current else None,
        "base_url": reverse("medium", args=[found.code]),
    }
    status = 422 if failed and is_htmx(request) else 200
    if not is_htmx(request):
        return render(request, EDIT_PAGE, context, status=status)
    response = render(request, EDIT_FORM, context, status=status)
    if top:  # the message may be off screen, above the Save button
        response["HX-Reswap"] = "outerHTML show:top"
    return response
