"""The local page. It shows what the desk says and decides nothing itself."""

from flask import Flask, redirect, render_template, request, url_for
from werkzeug.wrappers import Response

from comment_agent.desk import Desk


def create_app(desk: Desk) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def show() -> str:
        return render_template("page.html", waiting=desk.waiting(), sent="sent" in request.args)

    @app.post("/comments/<comment_id>/send")
    def send(comment_id: str) -> str | Response:
        text = request.form["text"]
        problem = desk.send(comment_id, text)
        if problem is not None:
            return render_template(
                "page.html", waiting=desk.waiting(), problem=problem, refused_id=comment_id, typed=text
            )
        # A redirect, so that reloading the page does not send the form again.
        return redirect(url_for("show", sent="yes"))

    return app
