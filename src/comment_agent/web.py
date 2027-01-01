"""The local page. It shows what the desk says and refuses requests from other websites."""

from flask import Flask, abort, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

from comment_agent.desk import Desk, Group, MayHaveArrived


def create_app(desk: Desk) -> Flask:
    app = Flask(__name__)
    # Flask refuses every host name that is not in this list. Without it, the owner of a website could
    # point its name at this computer, and the browser would treat our page as part of that website.
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]

    @app.before_request
    def refuse_other_websites() -> None:
        # The browser says in "Origin" which website a form was sent from.
        if request.method != "GET" and request.origin != request.host_url.rstrip("/"):
            abort(403, "This request did not come from our own page.")

    @app.after_request
    def forbid_embedding(response: Response) -> Response:
        # Another website could otherwise lay our button invisibly under one of its own.
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    def page(**details: str | None) -> str:
        # Asked first: a draft that gets ready in between is then shown, and not missing without a word.
        is_refreshing = desk.is_refreshing()
        waiting = desk.waiting()
        return render_template(
            "page.html",
            is_refreshing=is_refreshing,
            waiting=waiting,
            groups={group: [item for item in waiting if item.group == group] for group in Group},
            channel_name=desk.channel_name(),
            sent_count=desk.sent_count(),
            locked=desk.locked(),
            could_not_collect=desk.could_not_collect,
            total_cost=desk.total_cost(),
            **details,
        )

    @app.get("/")
    def show() -> str:
        return page(done=request.args.get("done"))

    @app.post("/refresh")
    def refresh() -> Response:
        desk.refresh()
        return redirect(url_for("show", done="refreshed"))

    @app.post("/comments/<comment_id>/send")
    def send(comment_id: str) -> str | Response:
        text = request.form["text"]
        try:
            problem = desk.send(comment_id, text)
        except MayHaveArrived:
            return redirect(url_for("show", done="unclear"))
        if problem is not None:
            return page(problem=f"Not sent: {problem}.", refused_id=comment_id, typed=text)
        # A redirect, so that reloading the page does not send the form again.
        return redirect(url_for("show", done="sent"))

    @app.post("/comments/<comment_id>/dismiss")
    def dismiss(comment_id: str) -> str | Response:
        problem = desk.dismiss(comment_id)
        if problem is not None:
            return page(problem=f"Not dismissed: {problem}.")
        return redirect(url_for("show", done="dismissed"))

    @app.post("/comments/<comment_id>/there")
    def there(comment_id: str) -> str | Response:
        problem = desk.settle(comment_id, arrived=True)
        if problem is not None:
            return page(problem=f"Nothing changed: {problem}.")
        return redirect(url_for("show", done="there"))

    @app.post("/comments/<comment_id>/not-there")
    def not_there(comment_id: str) -> str | Response:
        problem = desk.settle(comment_id, arrived=False)
        if problem is not None:
            return page(problem=f"Nothing changed: {problem}.")
        return redirect(url_for("show", done="not-there"))

    return app
