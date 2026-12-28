from django.http import HttpResponsePermanentRedirect, HttpResponseRedirect

from .models import RedirectRule


class RedirectMiddleware:
    """Applies admin-configured 301/302 redirects cleanly."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if not path.startswith(("/api/", "/static/", "/media/", "/assets/", "/django-admin/")):
            try:
                rule = RedirectRule.objects.filter(source_path=path, is_active=True).first()
                if rule:
                    RedirectRule.objects.filter(pk=rule.pk).update(hits=rule.hits + 1)
                    if rule.status_code == 301:
                        return HttpResponsePermanentRedirect(rule.target_path)
                    return HttpResponseRedirect(rule.target_path)
            except Exception:
                # Safe during initial migrations before tables exist
                pass
        return self.get_response(request)
