from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Product


@receiver(post_delete, sender=Product)
def delete_product_image(sender, instance, **kwargs):
    """Remove the image file once the product row is really gone.

    Django does not delete files when a row is deleted. Waiting for the commit
    means a rolled-back delete does not leave a product without its image.
    """
    image = instance.image
    if image:
        transaction.on_commit(lambda: image.storage.delete(image.name))
