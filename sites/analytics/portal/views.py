from django.shortcuts import redirect, render


def home(request):
    """Signed out, every page leads to the login page. (Client sign-in and the pages behind it
    are the next step of the build: until then nobody is ever signed in here.)"""
    return redirect("login")


def login(request):
    """Email and password, given to the client by the owner. One message for every kind of
    wrong details, so the page never tells which emails have an account."""
    error = ""
    if request.method == "POST":
        error = "That email and password don't match. Check them and try again."
    return render(request, "portal/login.html", {"error": error, "email": request.POST.get("email", "")})
