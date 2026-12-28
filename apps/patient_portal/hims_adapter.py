"""HIMS Adapter interface (Phase 5). Zero dummy patient data returned in production."""


class HIMSNotConnectedError(RuntimeError):
    pass


class HIMSAdapter:
    """Contract to connect Lab, Radiology, Pharmacy, IPD, and Billing REST APIs."""

    def get_appointments(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")

    def get_lab_reports(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")

    def get_radiology_reports(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")

    def get_prescriptions(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")

    def get_discharge_summaries(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")

    def get_bills(self, uhid: str):
        raise HIMSNotConnectedError("HIMS API credentials are not configured yet.")
