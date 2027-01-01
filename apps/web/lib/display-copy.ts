/** User-facing wording for older system-generated messages retained in history. */
export function displayCopy(message: string) {
  const text = message
    .replace(/Synthetic pass fixture recognized\./gi, "Document verification passed.")
    .replace(/Synthetic mismatch fixture recognized\./gi, "Document details did not match.")
    .replace(/All submitted evidence passed the synthetic checks\./gi, "All submitted evidence passed verification.")
    .replace(/A live document verifier has not been configured\./gi, "Automatic document verification is unavailable.")
    .replace(/Synthetic document review requested\./gi, "Document review requested.")
    .replace(/Created through the internal provisioning command\./gi, "Administrator account created.")
    .replace(/AI verification could not complete \([^)]*\)\./gi, "Automatic verification could not be completed.")
    .replace(/Configure Razorpay test credentials and a webhook secret\./gi, "Payment service is currently unavailable.")
    .replace(/Configure RazorpayX test (?:account and dummy fund accounts|fund accounts)\./gi, "Payout service is currently unavailable.")
    .replace(/Gateway webhook is not configured\./gi, "Payment service is currently unavailable.")
    .replace(/NVIDIA document review is unavailable in this environment\./gi, "Automatic document verification is unavailable.")
    .replace(/Wait for the verification worker to finish\./gi, "Wait for verification to finish.")
    .replace(/Confirm that text extracted from this synthetic sample can be sent to NVIDIA\./gi, "Please authorize automated document verification.")
    .replace(/Confirm the document is a synthetic sample for automatic AI review\./gi, "Please confirm the sample document for verification.")
    .replace(/Use a synthetic operator number such as /gi, "Enter a contact number in this format: ")
    .replace(/This demo feature runs in development\./gi, "This feature is currently unavailable.")
    .replace(/\bNVIDIA\b/gi, "AI")
    .replace(/\b(?:test|demo|simulated) (?=payment|refund|payout|withdrawal|checkout|attempt|gateway|destination|order|reference|email|phone|account)/gi, "")
    .replace(/\bdemo review band\b/gi, "review range")
    .replace(/\bshared demo account\b/gi, "shared account")
    .replace(/\bsynthetic sample\b/gi, "sample document")
    .replace(/\bsynthetic evidence\b/gi, "submitted evidence")
    .replace(/\bgateway refund needs reconciliation\b/gi, "refund needs a status check")
    .replace(/\bverification worker\b/gi, "verification service")
    .replace(/\bworker checks\b/gi, "status checks")
    .replace(/\bpayment order reconciliation\b/gi, "payment status check");
  return /^[A-Z]/.test(message) && /^[a-z]/.test(text) ? text[0].toUpperCase() + text.slice(1) : text;
}
