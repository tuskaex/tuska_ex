/** A phone number as a WhatsApp link, or a tel: link when it has no digits. */
export function whatsappHref(phone: string): string {
  const digits = phone.replace(/\D/g, '')
  return digits ? `https://wa.me/${digits}` : `tel:${phone}`
}
