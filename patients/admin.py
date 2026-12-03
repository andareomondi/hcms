"""Admin registrations. Clinical and audit records are read-only; catalogues are editable."""
from hospital_system.admin_helpers import register_config, register_readonly
from .models import Allergen, AllergenClass, PatientMerge, Patient, PatientAllergy, PatientRelationship, PatientAllergyStatus, PatientChangeRequest, PatientConsent, PatientContact, PatientDeath, PatientIdentifier, PatientNumberCounter, PatientProfile, PatientStatusChange, PossibleDuplicate

register_readonly(Patient)
register_readonly(PatientAllergy)
register_readonly(PatientAllergyStatus)
register_readonly(PatientChangeRequest)
register_readonly(PatientConsent)
register_readonly(PatientContact)
register_readonly(PatientDeath)
register_readonly(PatientIdentifier)
register_readonly(PatientNumberCounter)
register_readonly(PatientProfile)
register_readonly(PatientStatusChange)
register_readonly(PossibleDuplicate)
register_readonly(PatientRelationship)
register_config(AllergenClass)
register_config(Allergen)
register_readonly(PatientMerge)
