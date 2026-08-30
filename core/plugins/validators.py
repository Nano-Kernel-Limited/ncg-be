from django.core.validators import RegexValidator

phone_number_validator = RegexValidator(
    regex=r"^\+?1?\d{9,15}$",
    message="Phone number must be entered in the format: '+999999999'. Up to 15 digits allowed.",
)

pan_number_validator = RegexValidator(
    regex=r"^[A-Z]{5}[0-9]{4}[A-Z]$",
    message="PAN number must be in the format: 'AAAAA9999A'.",
)

aadhar_number_validator = RegexValidator(
    regex=r"^\d{4}\s?\d{4}\s?\d{4}$",
    message="Aadhar number must be in the format: 'XXXX XXXX XXXX'.",
)

gst_number_validator = RegexValidator(
    regex=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1}$",
    message="GST number must be in the format: '99AAAAAAA0000A1Z'.",
)

ifsc_code_validator = RegexValidator(
    regex=r"^[A-Z]{4}0[A-Z0-9]{6}$",
    message="IFSC code must be in the format: 'AAAA0000000'.",
)
max_6_digit_validator = RegexValidator(
    regex=r"^[1-6]{1,6}$",
    message="Only 1 to 6 can be entered.",
)
badge_number_validator = RegexValidator(
    regex=r"^[A-Z0-9]+$",
    message="Badge number accepts only uppercase letters and numbers.",
)
lic_number_validator = RegexValidator(
    regex=r"^\d{9}$", message="LIC number must be exactly 9 digits."
)
check_leaf_number_validator = RegexValidator(
    regex=r"^\d{6}$", message="Leaf number must be exactly 6 digits."
)
tan_number_validator = RegexValidator(
    regex=r"^[A-Z]{4}[0-9]{5}[A-Z]$", message="TAN must be in the format: 'AAAA99999A'."
)
