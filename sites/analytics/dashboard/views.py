from django.http import HttpResponse


def healthz(request):
    """Answers on every host: Docker's health check asks this to know the app is up."""
    return HttpResponse("ok", content_type="text/plain")
