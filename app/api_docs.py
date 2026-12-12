"""FastAPI documentation with pinned browser assets and a content security policy."""
from base64 import b64encode
from hashlib import sha256
import re

from fastapi import APIRouter, Request
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html, get_swagger_ui_oauth2_redirect_html
from fastapi.responses import HTMLResponse

router = APIRouter(include_in_schema=False)

SWAGGER_JS = (
    "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.34.1/swagger-ui-bundle.js",
    "sha384-XFYN47VzPiDY6qPtxYKg0nqUeW/upo20xf1j2SUE7gT/i35FJB4cuS/71Iegzk8Z",
)
SWAGGER_CSS = (
    "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.34.1/swagger-ui.css",
    "sha384-4c3vsE5f+trhFyHrFrLM1fFGUn531NIaC7dcqEWIJdoRQJ5CkJbSuSCwXLpaS1KF",
)
REDOC_JS = (
    "https://cdn.jsdelivr.net/npm/redoc@2.5.3/bundles/redoc.standalone.js",
    "sha384-xiEssMQFSpSfLbzRZCGfxxIM5QDb2DTrU6vyoZdp2sV1L6pmOMy6MpTtUoLbpC96",
)


def protected_docs(page, *, scripts=(), styles=(), worker="'none'", images=""):
    html = page.body.decode("utf-8")
    for url, integrity in (*scripts, *styles):
        html = html.replace(f'"{url}"', f'"{url}" integrity="{integrity}" crossorigin="anonymous"')
    # Hash only the inline scripts in the framework's fixed documentation templates.
    allowed_scripts = [f"'{integrity}'" for _, integrity in scripts]
    for script in re.findall(r"<script>(.*?)</script>", html, re.DOTALL):
        digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
        allowed_scripts.append(f"'sha256-{digest}'")
    script_source = " ".join(allowed_scripts) or "'none'"
    style_source = "https://cdn.jsdelivr.net 'unsafe-inline'" if styles else "'unsafe-inline'"
    policy = (
        "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
        f"script-src {script_source}; style-src {style_source}; "
        f"img-src 'self' data:{images}; connect-src 'self'; worker-src {worker}"
    )
    return HTMLResponse(html, headers={"Content-Security-Policy": policy})


@router.get("/docs")
def swagger(request: Request):
    prefix = request.scope.get("root_path", "").rstrip("/")
    page = get_swagger_ui_html(
        openapi_url=f"{prefix}/openapi.json", title=f"{request.app.title} - Swagger UI",
        swagger_js_url=SWAGGER_JS[0], swagger_css_url=SWAGGER_CSS[0], swagger_favicon_url="data:,",
        oauth2_redirect_url=f"{prefix}/docs/oauth2-redirect", swagger_ui_parameters={"validatorUrl": None},
    )
    return protected_docs(page, scripts=(SWAGGER_JS,), styles=(SWAGGER_CSS,))


@router.get("/redoc")
def redoc(request: Request):
    prefix = request.scope.get("root_path", "").rstrip("/")
    page = get_redoc_html(
        openapi_url=f"{prefix}/openapi.json", title=f"{request.app.title} - ReDoc",
        redoc_js_url=REDOC_JS[0], redoc_favicon_url="data:,", with_google_fonts=False,
    )
    return protected_docs(page, scripts=(REDOC_JS,), worker="blob:",
                          images=" https://cdn.redoc.ly/redoc/logo-mini.svg")


@router.get("/docs/oauth2-redirect")
def oauth_redirect():
    return protected_docs(get_swagger_ui_oauth2_redirect_html())
