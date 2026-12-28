from django.contrib import admin

from .models import ConsentRecord, SiteSettings

admin.site.register(SiteSettings)
admin.site.register(ConsentRecord)
