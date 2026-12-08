from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import DEFAULT_SUBSYSTEM_POWER, Satellite, SubsystemConfig


@receiver(post_save, sender=Satellite)
def create_subsystems(sender, instance, created, **kwargs):
    """Every satellite gets one configuration row per subsystem."""
    if created:
        for code, _label in SubsystemConfig.SUBSYSTEMS:
            SubsystemConfig.objects.get_or_create(
                satellite=instance, subsystem=code,
                defaults={"nominal_power_w": DEFAULT_SUBSYSTEM_POWER[code]},
            )
