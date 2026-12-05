from django.utils.cache import add_never_cache_headers, patch_cache_control


class NoStoreForSignedInMiddleware:
    """Pages rendered for a signed-in student contain private data (contacts, own and hidden listings).

    Mark them no-store so the browser does not keep them: after sign-out the Back button
    must not show them again, and a shared computer must not keep them on disk.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        signed_in = request.user.is_authenticated  # read before the view; logout changes request.user
        response = self.get_response(request)
        if signed_in or request.user.is_authenticated:
            add_never_cache_headers(response)
            patch_cache_control(response, private=True)
        return response
