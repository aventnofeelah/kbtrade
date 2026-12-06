"""Remove uploaded files from storage when the row that owns them goes away."""
from django.db import transaction
from django.db.models.signals import post_delete, pre_save


def _delete_later(storage, name):
    if name:
        transaction.on_commit(lambda: storage.delete(name))


def cleanup_files(model, field_name):
    """Delete the stored file when its object is deleted, or when the file is replaced or cleared."""
    storage = model._meta.get_field(field_name).storage

    def on_delete(sender, instance, **kwargs):
        _delete_later(storage, getattr(instance, field_name).name)

    def on_save(sender, instance, **kwargs):
        if instance.pk is None or kwargs.get("raw"):
            return
        old = sender._base_manager.filter(pk=instance.pk).values_list(field_name, flat=True).first()
        if old and old != (getattr(instance, field_name).name or ""):
            _delete_later(storage, old)

    uid = f"cleanup-{model._meta.label_lower}-{field_name}"
    post_delete.connect(on_delete, sender=model, weak=False, dispatch_uid=uid + "-delete")
    pre_save.connect(on_save, sender=model, weak=False, dispatch_uid=uid + "-save")
