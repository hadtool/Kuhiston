from django.contrib.admin.apps import AdminConfig


class KuhistonAdminConfig(AdminConfig):
    default_site = "kuhiston.admin_site.KuhistonAdminSite"
