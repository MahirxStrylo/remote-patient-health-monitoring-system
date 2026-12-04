/**
 * Shared GSM 03.38 (GSM-7 + Extension Table) vs Standard GSM UCS-2 segment estimator
 * and prescription-to-SMS text formatter matching backend `sms_encoding.py` and
 * `format_prescription_sms()` rules.
 */

const GSM7_BASIC_SET = new Set(
  Array.from(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNO" +
      "PQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
  )
);
const GSM7_EXT_SET = new Set(Array.from("\f^{}\\[~]|€"));

export interface SmsComposerAnalysis {
  encoding: 'GSM7' | 'UCS2' | 'UNSUPPORTED';
  charCount: number;
  units: number;
  segments: number;
  unsupportedChar?: string;
}

export function analyzeSmsComposer(text: string): SmsComposerAnalysis {
  if (!text) {
    return { encoding: 'GSM7', charCount: 0, units: 0, segments: 0 };
  }
  const chars = Array.from(text);
  for (const ch of chars) {
    const cp = ch.codePointAt(0) ?? 0;
    if (cp > 0xffff || (cp >= 0xd800 && cp <= 0xdfff)) {
      return {
        encoding: 'UNSUPPORTED',
        charCount: text.length,
        units: text.length,
        segments: 0,
        unsupportedChar: `U+${cp.toString(16).toUpperCase()}`,
      };
    }
  }
  const costs: number[] = chars.map((ch) =>
    GSM7_BASIC_SET.has(ch) && ch !== '\x1b' ? 1 : GSM7_EXT_SET.has(ch) ? 2 : 0
  );
  const isPureGsm7 = costs.every((c) => c > 0);
  if (isPureGsm7) {
    const totalSeptets = costs.reduce<number>((s, c) => s + c, 0);
    if (totalSeptets <= 160) {
      return { encoding: 'GSM7', charCount: chars.length, units: totalSeptets, segments: 1 };
    }
    let segs = 0;
    let cur = 0;
    for (const c of costs) {
      if (cur + c > 153) {
        segs += 1;
        cur = c;
      } else {
        cur += c;
      }
    }
    if (cur > 0) segs += 1;
    return { encoding: 'GSM7', charCount: chars.length, units: totalSeptets, segments: segs };
  }
  const ucs2Units = text.length;
  const segs = ucs2Units <= 70 ? 1 : Math.ceil(ucs2Units / 67);
  return { encoding: 'UCS2', charCount: chars.length, units: ucs2Units, segments: segs };
}

function collapseWs(value?: string | null): string {
  if (!value) return '';
  return value.trim().replace(/\s+/g, ' ');
}

export function formatPrescriptionSms(rx: {
  medication?: string | null;
  dosage?: string | null;
  frequency?: string | null;
  duration?: string | null;
  instructions?: string | null;
  follow_up_date?: string | null;
}): string {
  const med = collapseWs(rx.medication);
  if (!med) return '';

  const regimen = [collapseWs(rx.dosage), collapseWs(rx.frequency), collapseWs(rx.duration)].filter(Boolean);
  const head = regimen.length > 0 ? `Rx: ${med} (${regimen.join(', ')}).` : `Rx: ${med}.`;

  const parts = [head];
  const instr = collapseWs(rx.instructions);
  if (instr) {
    parts.push(/[.!?]$/.test(instr) ? instr : `${instr}.`);
  }

  const followUp = collapseWs(rx.follow_up_date);
  if (followUp) {
    parts.push(`Follow-up: ${followUp}`);
  }

  return parts.join(' ');
}
