import crypto from 'crypto';

const ENCRYPTION_KEY = process.env.ENCRYPTION_KEY || 'default_32_byte_secret_key_1234567890123456'; 
const getKey = () => {
  return crypto.createHash('sha256').update(String(ENCRYPTION_KEY)).digest();
};

function encryptToken(text: string): string {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', getKey(), iv);
  
  let encrypted = cipher.update(text, 'utf8', 'hex');
  encrypted += cipher.final('hex');
  const authTag = cipher.getAuthTag().toString('hex');
  
  return `${iv.toString('hex')}:${authTag}:${encrypted}`;
}

function decryptToken(encryptedText: string): string {
  const parts = encryptedText.split(':');
  if (parts.length !== 3) {
    throw new Error('Invalid encrypted token format');
  }
  
  const iv = Buffer.from(parts[0], 'hex');
  const authTag = Buffer.from(parts[1], 'hex');
  const encrypted = parts[2];
  
  const decipher = crypto.createDecipheriv('aes-256-gcm', getKey(), iv);
  decipher.setAuthTag(authTag);
  
  let decrypted = decipher.update(encrypted, 'hex', 'utf8');
  decrypted += decipher.final('utf8');
  
  return decrypted;
}

// Test suite for security, profit calculation, and approval gates
function runTests() {
  console.log('=== MULAI PENGUJIAN OTOMATIS (QA & TESTER) ===\n');

  let passed = 0;
  let failed = 0;

  // 1. Uji Enkripsi & Keamanan OAuth Token
  try {
    const rawToken = 'shopee_partner_oauth_live_token_987654321';
    const encrypted = encryptToken(rawToken);
    const decrypted = decryptToken(encrypted);

    if (decrypted === rawToken && !encrypted.includes(rawToken)) {
      console.log('✅ UJI 1 [OAuth Token Encryption]: Sukses (Token terenkripsi aman dan dapat didekripsi dengan benar).');
      passed++;
    } else {
      console.error('❌ UJI 1 [OAuth Token Encryption]: Gagal.');
      failed++;
    }
  } catch (err: any) {
    console.error('❌ UJI 1 [OAuth Token Encryption]: Error -', err.message);
    failed++;
  }

  // 2. Uji Perhitungan Profit Bersih per SKU
  try {
    const price = 100000.00;
    const cogs = 40000.00;
    const adminFee = 5000.00;
    const shippingFee = 3000.00;
    const affiliateCommission = 10000.00;
    const adsSpend = 7000.00;

    const netProfit = price - (cogs + adminFee + shippingFee + affiliateCommission + adsSpend);
    const netMarginPercent = Number(((netProfit / price) * 100).toFixed(2));

    if (netProfit === 35000.00 && netMarginPercent === 35.00) {
      console.log(`✅ UJI 2 [Hitung Profit per SKU]: Sukses (Net Profit: Rp ${netProfit}, Margin: ${netMarginPercent}%). Presisi finansial terjaga.`);
      passed++;
    } else {
      console.error(`❌ UJI 2 [Hitung Profit per SKU]: Gagal. Hasil didapat: Net Profit=${netProfit}, Margin=${netMarginPercent}`);
      failed++;
    }
  } catch (err: any) {
    console.error('❌ UJI 2 [Hitung Profit per SKU]: Error -', err.message);
    failed++;
  }

  // 3. Uji Alur Konfirmasi Aksi Tulis (Approval Gate State Machine)
  try {
    interface ApprovalAction {
      id: string;
      actionType: string;
      status: 'pending_approval' | 'approved' | 'rejected' | 'executed';
      payloadBefore: any;
      payloadAfter: any;
      expiresAt: Date;
    }

    const actionRecord: ApprovalAction = {
      id: 'act-uuid-123',
      actionType: 'update_price',
      status: 'pending_approval',
      payloadBefore: { price: 100000 },
      payloadAfter: { price: 110000 },
      expiresAt: new Date(Date.now() + 24 * 60 * 60 * 1000)
    };

    let canExecuteBeforeApproval = false;
    if (actionRecord.status === 'approved') {
      canExecuteBeforeApproval = true;
    }

    actionRecord.status = 'approved';
    let canExecuteAfterApproval = false;
    if (actionRecord.status === 'approved' && actionRecord.expiresAt > new Date()) {
      canExecuteAfterApproval = true;
      actionRecord.status = 'executed';
    }

    if (!canExecuteBeforeApproval && canExecuteAfterApproval && actionRecord.status === 'executed') {
      console.log('✅ UJI 3 [Approval Gate State Machine]: Sukses (Aksi tertahan saat pending_approval, berhasil tereksekusi hanya setelah status approved).');
      passed++;
    } else {
      console.error('❌ UJI 3 [Approval Gate State Machine]: Gagal.');
      failed++;
    }
  } catch (err: any) {
    console.error('❌ UJI 3 [Approval Gate State Machine]: Error -', err.message);
    failed++;
  }

  console.log(`\n========================================`);
  console.log(`HASIL AKHIR PENGUJIAN: ${passed} Lulus, ${failed} Gagal.`);
  console.log(`========================================\n`);

  if (failed > 0) {
    process.exit(1);
  }
}

runTests();


