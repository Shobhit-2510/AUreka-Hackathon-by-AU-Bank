/**
 * [MOCK DATA - FOR REFERENCE & AUTOMATED UI RENDERING TESTS ONLY]
 * Not invoked during live runtime when the FastAPI backend is unavailable.
 */
export const MOCK_SAMPLE_RESPONSES = {
  savingsBalance: {
    answer:
      'AU Bank offers multiple savings account variants with different balance requirements.\nHere are the key details:\n\n• **AU Value Savings Account**\n  - **Urban Branches:** ₹10,000 Average Monthly Balance (AMB) or Fixed Deposit of ₹1,00,000\n  - **Core Branches:** ₹5,000 Average Monthly Balance (AMB) or Fixed Deposit of ₹50,000\n• **AU BSBDA Savings Account**\n  - No minimum balance requirement.',
    sources: [
      { title: 'AU Bank – Savings Account', url: 'https://www.au.bank.in/' },
      { title: 'Service Fees', url: 'https://www.au.bank.in/' },
    ],
    suggested_questions: [
      'Account variants',
      'Service charges',
      'Eligibility criteria',
      'Account opening process',
    ],
    status: 'mock_test_only',
  },
};
