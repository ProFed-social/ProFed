# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from html import escape
import logging

from fastapi import HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute

from profed.core.readiness import NotReady

from .templating import environment


logger = logging.getLogger(__name__)

KNOWN = {400: ("That did not work", "The server could not make sense of this request. Going back and trying again "
               "usually helps."),
         401: ("Please sign in", "This page is only there for signed-in people."),
         403: ("Not allowed", "Your account may not do this."),
         404: ("Not found", "There is nothing at this address. The post or profile may have been deleted, or the link "
               "may be wrong."),
         502: ("The server is not answering", "Part of this instance did not answer in time. This is often temporary, "
               "so trying again usually works."),
         503: ("Not ready yet", "This instance is still starting up and cannot answer yet. Please try again in a "
               "moment.")}

GENERIC = ("Something went wrong", "This instance ran into a problem it did not expect. The administrator can see the "
           "details in the server log.")

BARE_PAGE = ('<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8"><title>{title}</title></head>\n'
             "<body><h1>{title}</h1>\n<p>{message}</p>\n</body>\n</html>\n")

BARE_FRAGMENT = '<p class="inline-error" role="alert">{message}</p>\n'


class ClientError(Exception):
    def __init__(self, status_code: int, title: str, message: str, retry: str | None = None):
        super().__init__(title)
        self.status_code = status_code
        self.title = title
        self.message = message
        self.retry = retry


def described(status_code: int) -> ClientError:
    title, message = KNOWN.get(status_code, GENERIC)

    return ClientError(status_code, title, message)


def rendered(request: Request, error: ClientError) -> HTMLResponse:
    fragment = bool(request.headers.get("hx-request"))

    try:
        template = environment().get_template("error_fragment.html" if fragment else "error.html")
        text = template.render(title=error.title, message=error.message, retry=error.retry)
    except Exception:
        logger.exception("the error page for %s %s could not be rendered", request.method, request.url.path)

        text = (BARE_FRAGMENT if fragment else BARE_PAGE).format(title=escape(error.title),
                                                                 message=escape(error.message))

    return HTMLResponse(text, status_code=error.status_code)


async def page(request: Request, error: ClientError) -> HTMLResponse:
    return rendered(request, error)


class ClientRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def answered(request: Request) -> Response:
            try:
                return await handle(request)
            except ClientError as error:
                return rendered(request, error)
            except NotReady:
                logger.warning("client route %s %s is not ready yet", request.method, request.url.path)

                return rendered(request, described(503))
            except HTTPException as error:
                return rendered(request, described(error.status_code))
            except RequestValidationError:
                return rendered(request, described(400))
            except Exception:
                logger.exception("client route %s %s failed", request.method, request.url.path)

                return rendered(request, described(500))

        return answered


def mount(app) -> None:
    app.add_exception_handler(ClientError, page)

