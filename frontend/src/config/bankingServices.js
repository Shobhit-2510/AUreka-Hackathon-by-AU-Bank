/**
 * Centralized Banking Services Discovery Configuration for AUra Embedded Widget.
 * Every service category and guided prompt is mapped strictly to verified public
 * AU Small Finance Bank (au.bank.in) domains indexed in the RAG corpus.
 * Questions act strictly as backend discovery prompts (never hardcoded answers).
 */

export const DEFAULT_BANKING_SERVICES = [
  {
    id: 'accounts',
    title: 'Account Services',
    icon: 'Landmark',
    description: 'Explore AU Savings, Salary, Current Accounts, and locker services.',
    enabled: true,
    displayOrder: 1,
    localizedLabels: {
      English: 'Account Services',
      Hindi: 'खाता सेवाएं',
      Hinglish: 'Account Services',
    },
    localizedDescriptions: {
      English: 'Explore AU Savings, Salary, Current Accounts, and balance rules.',
      Hindi: 'AU सेविंग्स, सैलरी, करंट अकाउंट और न्यूनतम बैलेंस नियम जानें।',
      Hinglish: 'AU Savings, Salary, Current Accounts aur balance rules explore karein.',
    },
    localizedQuestions: {
      English: [
        'What types of savings accounts are available?',
        'What documents are required to open an account?',
        'What is the minimum balance requirement?',
        'Compare available savings accounts.',
        'How can I open an account?',
      ],
      Hindi: [
        'कौन-कौन से सेविंग्स अकाउंट उपलब्ध हैं?',
        'खाता खोलने के लिए कौन से दस्तावेज़ चाहिए?',
        'न्यूनतम बैलेंस की आवश्यकता क्या है?',
        'उपलब्ध सेविंग्स अकाउंट की तुलना करें।',
        'मैं खाता कैसे खोल सकता हूँ?',
      ],
      Hinglish: [
        'Kaun-kaun se savings accounts available hain?',
        'Account kholne ke liye kaun se documents chahiye?',
        'Minimum balance requirement kya hai?',
        'Available savings accounts ko compare karein.',
        'Main account kaise open kar sakta hoon?',
      ],
    },
  },
  {
    id: 'fixed-deposits',
    title: 'Fixed Deposits',
    icon: 'PiggyBank',
    description: 'Discover FD tenures, interest rules, tax-saving FD, and sweep-in options.',
    enabled: true,
    displayOrder: 2,
    localizedLabels: {
      English: 'Fixed Deposits',
      Hindi: 'फिक्स्ड डिपॉजिट',
      Hinglish: 'Fixed Deposits',
    },
    localizedDescriptions: {
      English: 'Check FD options, tenures, premature withdrawal, and opening steps.',
      Hindi: 'FD विकल्प, अवधि, समयपूर्व निकासी और खोलने की प्रक्रिया जानें।',
      Hinglish: 'FD options, tenures, premature withdrawal aur opening steps dekhein.',
    },
    localizedQuestions: {
      English: [
        'What are the latest FD interest rates?',
        'What is the minimum deposit amount?',
        'What deposit tenures are available?',
        'What are the premature withdrawal rules?',
        'How can I open a fixed deposit?',
      ],
      Hindi: [
        'नवीनतम FD ब्याज दरें क्या हैं?',
        'FD के लिए न्यूनतम जमा राशि क्या है?',
        'कौन-कौन सी जमा अवधियाँ उपलब्ध हैं?',
        'समयपूर्व निकासी के नियम क्या हैं?',
        'मैं फिक्स्ड डिपॉजिट कैसे खोल सकता हूँ?',
      ],
      Hinglish: [
        'Latest FD interest rates kya hain?',
        'Minimum FD deposit amount kitna hai?',
        'Kaun-kaun se deposit tenures available hain?',
        'Premature withdrawal rules kya hain?',
        'Main Fixed Deposit kaise open kar sakta hoon?',
      ],
    },
  },
  {
    id: 'recurring-deposits',
    title: 'Recurring Deposits',
    icon: 'CalendarClock',
    description: 'Explore Regular and Step-Up Recurring Deposits and RD interest rules.',
    enabled: true,
    displayOrder: 3,
    localizedLabels: {
      English: 'Recurring Deposits',
      Hindi: 'आवर्ती जमा (RD)',
      Hinglish: 'Recurring Deposits',
    },
    localizedDescriptions: {
      English: 'Explore Regular RD and Step-Up RD options, rates, and tenures.',
      Hindi: 'रेगुलर RD और स्टेप-अप RD विकल्प, ब्याज दरें और अवधि जानें।',
      Hinglish: 'Regular aur Step-Up RD options, rates aur tenures check karein.',
    },
    localizedQuestions: {
      English: [
        'What recurring deposit options are available?',
        'What are the latest RD interest rates?',
        'What is Step-Up Recurring Deposit?',
        'How can I start an RD through AU 0101?',
      ],
      Hindi: [
        'कौन-कौन से रिकरिंग डिपॉजिट (RD) विकल्प उपलब्ध हैं?',
        'नवीनतम RD ब्याज दरें क्या हैं?',
        'स्टेप-अप रिकरिंग डिपॉजिट क्या है?',
        'AU 0101 से RD कैसे शुरू कर सकते हैं?',
      ],
      Hinglish: [
        'Kaun-kaun se Recurring Deposit options available hain?',
        'Latest RD interest rates kya hain?',
        'Step-Up Recurring Deposit kya hai?',
        'AU 0101 se RD kaise start karein?',
      ],
    },
  },
  {
    id: 'overdraft',
    title: 'Overdraft Services',
    icon: 'Wallet',
    description: 'Learn about Overdraft against Fixed Deposit and business overdraft facilities.',
    enabled: true,
    displayOrder: 4,
    localizedLabels: {
      English: 'Overdraft Services',
      Hindi: 'ओवरड्राफ्ट सेवाएं',
      Hinglish: 'Overdraft Services',
    },
    localizedDescriptions: {
      English: 'Learn about Overdraft against Fixed Deposit and working capital OD.',
      Hindi: 'FD पर ओवरड्राफ्ट और बिजनेस ओवरड्राफ्ट सुविधाओं के बारे में जानें।',
      Hinglish: 'Overdraft against Fixed Deposit aur business overdraft ke baare mein jaanein.',
    },
    localizedQuestions: {
      English: [
        'What is Overdraft against Fixed Deposit?',
        'How does a business overdraft facility work?',
        'What are the eligibility conditions for an overdraft?',
        'How can I request an overdraft against FD?',
      ],
      Hindi: [
        'फिक्स्ड डिपॉजिट पर ओवरड्राफ्ट क्या है?',
        'बिजनेस ओवरड्राफ्ट सुविधा कैसे काम करती है?',
        'ओवरड्राफ्ट के लिए पात्रता शर्तें क्या हैं?',
        'FD पर ओवरड्राफ्ट के लिए अनुरोध कैसे करें?',
      ],
      Hinglish: [
        'Overdraft against Fixed Deposit kya hai?',
        'Business overdraft facility kaise kaam karti hai?',
        'Overdraft ke liye eligibility conditions kya hain?',
        'FD par overdraft ke liye kaise apply karein?',
      ],
    },
  },
  {
    id: 'loan-eligibility',
    title: 'Loan Eligibility',
    icon: 'ClipboardCheck',
    description: 'Check eligibility guidelines and KYC/income documents for AU Bank loans.',
    enabled: true,
    displayOrder: 5,
    localizedLabels: {
      English: 'Loan Eligibility',
      Hindi: 'लोन पात्रता',
      Hinglish: 'Loan Eligibility',
    },
    localizedDescriptions: {
      English: 'Review eligibility criteria and required documents across AU loans.',
      Hindi: 'AU लोन के लिए पात्रता मानदंड और आवश्यक दस्तावेज़ देखें।',
      Hinglish: 'AU loans ke eligibility criteria aur required documents dekhein.',
    },
    localizedQuestions: {
      English: [
        'What are the eligibility criteria for a personal loan?',
        'What documents are required for a home loan?',
        'What are the gold loan eligibility and document rules?',
        'What documents are needed for a Loan Against Property?',
      ],
      Hindi: [
        'पर्सनल लोन के लिए पात्रता मानदंड क्या हैं?',
        'होम लोन के लिए कौन से दस्तावेज़ आवश्यक हैं?',
        'गोल्ड लोन की पात्रता और दस्तावेज़ नियम क्या हैं?',
        'प्रॉपर्टी पर लोन के लिए कौन से दस्तावेज़ चाहिए?',
      ],
      Hinglish: [
        'Personal loan ke liye eligibility criteria kya hai?',
        'Home loan ke liye kaun se documents required hain?',
        'Gold loan eligibility aur document rules kya hain?',
        'Loan Against Property ke liye kaun se documents chahiye?',
      ],
    },
  },
  {
    id: 'loans',
    title: 'Loan Services',
    icon: 'HandCoins',
    description: 'Explore Personal, Home, Vehicle, Gold, and Loan Against Property offerings.',
    enabled: true,
    displayOrder: 6,
    localizedLabels: {
      English: 'Loan Services',
      Hindi: 'लोन सेवाएं',
      Hinglish: 'Loan Services',
    },
    localizedDescriptions: {
      English: 'Discover loan products, application channels, and repayment guidance.',
      Hindi: 'लोन उत्पाद, आवेदन माध्यम और पुनर्भुगतान जानकारी प्राप्त करें।',
      Hinglish: 'Loan products, application channels aur repayment guidance dekhein.',
    },
    localizedQuestions: {
      English: [
        'What types of loans are available?',
        'What documents are required?',
        'What are the eligibility requirements?',
        'Where can I find repayment information?',
      ],
      Hindi: [
        'किस प्रकार के लोन उपलब्ध हैं?',
        'लोन के लिए कौन से दस्तावेज़ आवश्यक हैं?',
        'लोन की पात्रता शर्तें क्या हैं?',
        'लोन पुनर्भुगतान की जानकारी कहाँ मिल सकती है?',
      ],
      Hinglish: [
        'Kaun-kaun se types ke loans available hain?',
        'Loans ke liye kaun se documents chahiye?',
        'Loan eligibility requirements kya hain?',
        'Repayment information kahan mil sakti hai?',
      ],
    },
  },
  {
    id: 'credit-cards',
    title: 'Credit Cards',
    icon: 'CreditCard',
    description: 'Explore AU Bank credit cards, annual fees, eligibility, and rewards.',
    enabled: true,
    displayOrder: 7,
    localizedLabels: {
      English: 'Credit Cards',
      Hindi: 'क्रेडिट कार्ड',
      Hinglish: 'Credit Cards',
    },
    localizedDescriptions: {
      English: 'Compare AU credit card features, charges, eligibility, and application info.',
      Hindi: 'AU क्रेडिट कार्ड के लाभ, शुल्क, पात्रता और आवेदन जानकारी देखें।',
      Hinglish: 'AU credit cards ke features, charges, eligibility aur apply info dekhein.',
    },
    localizedQuestions: {
      English: [
        'What credit cards are available?',
        'Compare available credit cards.',
        'What are the eligibility requirements?',
        'What are the annual charges?',
        'How can I apply for a credit card?',
      ],
      Hindi: [
        'कौन-कौन से क्रेडिट कार्ड उपलब्ध हैं?',
        'उपलब्ध क्रेडिट कार्ड की तुलना करें।',
        'क्रेडिट कार्ड की पात्रता शर्तें क्या हैं?',
        'क्रेडिट कार्ड का वार्षिक शुल्क क्या है?',
        'क्रेडिट कार्ड के लिए आवेदन कैसे करें?',
      ],
      Hinglish: [
        'Kaun-kaun se credit cards available hain?',
        'Available credit cards ko compare karein.',
        'Credit card ke eligibility requirements kya hain?',
        'Annual charges kitne hain?',
        'Credit card ke liye apply kaise kar sakte hain?',
      ],
    },
  },
  {
    id: 'debit-cards',
    title: 'Debit Cards',
    icon: 'CreditCard',
    description: 'Check AU debit card variants, lounge benefits, daily limits, and card safety.',
    enabled: true,
    displayOrder: 8,
    localizedLabels: {
      English: 'Debit Cards',
      Hindi: 'डेबिट कार्ड',
      Hinglish: 'Debit Cards',
    },
    localizedDescriptions: {
      English: 'View debit card features, purchase limits, charges, and blocking help.',
      Hindi: 'डेबिट कार्ड सुविधाएं, सीमाएं, शुल्क और कार्ड ब्लॉक सहायता देखें।',
      Hinglish: 'Debit card features, daily limits, charges aur card block help dekhein.',
    },
    localizedQuestions: {
      English: [
        'What debit cards are offered by AU Bank?',
        'What are the daily purchase and ATM limits?',
        'Which debit cards offer airport lounge access?',
        'How do I block or hotlist a lost debit card?',
      ],
      Hindi: [
        'AU Bank कौन-कौन से डेबिट कार्ड प्रदान करता है?',
        'दैनिक खरीदारी और ATM निकासी की सीमा क्या है?',
        'किन डेबिट कार्ड पर एयरपोर्ट लाउंज एक्सेस मिलता है?',
        'खोए हुए डेबिट कार्ड को ब्लॉक या हॉटलिस्ट कैसे करें?',
      ],
      Hinglish: [
        'AU Bank kaun-kaun se debit cards offer karta hai?',
        'Daily purchase aur ATM withdrawal limits kya hain?',
        'Kaun se debit cards par airport lounge access milta hai?',
        'Lost debit card ko block ya hotlist kaise karein?',
      ],
    },
  },
  {
    id: 'investments',
    title: 'Investments',
    icon: 'ChartNoAxesCombined',
    description: 'Explore Mutual Funds, AU 3-in-1 Account, and life investment plans.',
    enabled: true,
    displayOrder: 9,
    localizedLabels: {
      English: 'Investments',
      Hindi: 'निवेश सेवाएं',
      Hinglish: 'Investments',
    },
    localizedDescriptions: {
      English: 'Discover Mutual Funds via AU 0101, 3-in-1 accounts, and investment plans.',
      Hindi: 'AU 0101 के माध्यम से म्यूचुअल फंड, 3-इन-1 खाता और निवेश योजनाएं देखें।',
      Hinglish: 'Mutual Funds via AU 0101, 3-in-1 account aur investment plans explore karein.',
    },
    localizedQuestions: {
      English: [
        'How can I invest in Mutual Funds on the AU 0101 app?',
        'What is the AU 3-in-1 Account?',
        'What investment plans are available with AU Bank?',
        'Where can I check Mutual Fund investment FAQs?',
      ],
      Hindi: [
        'मैं AU 0101 ऐप पर म्यूचुअल फंड में निवेश कैसे कर सकता हूँ?',
        'AU 3-इन-1 खाता क्या है?',
        'AU Bank में कौन सी निवेश योजनाएं उपलब्ध हैं?',
        'म्यूचुअल फंड निवेश के सामान्य प्रश्न कहाँ देख सकते हैं?',
      ],
      Hinglish: [
        'AU 0101 app par Mutual Funds mein invest kaise karein?',
        'AU 3-in-1 Account kya hai?',
        'AU Bank mein kaun se investment plans available hain?',
        'Mutual Fund investment FAQs kahan check kar sakte hain?',
      ],
    },
  },
  {
    id: 'digital-banking',
    title: 'Digital Banking',
    icon: 'Smartphone',
    description: 'Discover AU 0101 App, AU 0101 NetBanking, and Video Banking services.',
    enabled: true,
    displayOrder: 10,
    localizedLabels: {
      English: 'Digital Banking',
      Hindi: 'डिजिटल बैंकिंग',
      Hinglish: 'Digital Banking',
    },
    localizedDescriptions: {
      English: 'Learn about AU 0101 mobile app, NetBanking, and Video Banking.',
      Hindi: 'AU 0101 मोबाइल ऐप, नेटबैंकिंग और वीडियो बैंकिंग सेवाओं के बारे में जानें।',
      Hinglish: 'AU 0101 mobile app, NetBanking aur Video Banking features dekhein.',
    },
    localizedQuestions: {
      English: [
        'What services are available on the AU 0101 mobile banking app?',
        'How can I use AU 0101 NetBanking?',
        'How does AU Bank Video Banking work?',
        'What should I do if my registered phone is lost or stolen?',
      ],
      Hindi: [
        'AU 0101 मोबाइल बैंकिंग ऐप पर कौन सी सेवाएं उपलब्ध हैं?',
        'मैं AU 0101 नेटबैंकिंग का उपयोग कैसे कर सकता हूँ?',
        'AU Bank वीडियो बैंकिंग कैसे काम करती है?',
        'पंजीकृत फ़ोन खो जाने पर मुझे क्या करना चाहिए?',
      ],
      Hinglish: [
        'AU 0101 mobile banking app par kaun si services available hain?',
        'AU 0101 NetBanking kaise use kar sakte hain?',
        'AU Bank Video Banking kaise kaam karti hai?',
        'Agar registered phone lost ho jaye toh kya karein?',
      ],
    },
  },
  {
    id: 'insurance',
    title: 'Insurance',
    icon: 'ShieldCheck',
    description: 'Find information on insurance services, policy renewal, and claims.',
    enabled: true,
    displayOrder: 11,
    localizedLabels: {
      English: 'Insurance',
      Hindi: 'बीमा सेवाएं',
      Hinglish: 'Insurance',
    },
    localizedDescriptions: {
      English: 'Review insurance offerings, policy renewals, mandates, and claims.',
      Hindi: 'बीमा सेवाएं, पॉलिसी नवीनीकरण, मैंडेट और क्लेम जानकारी देखें।',
      Hinglish: 'Insurance offerings, policy renewal, mandate aur claim info dekhein.',
    },
    localizedQuestions: {
      English: [
        'What insurance services are offered by AU Bank?',
        'How can I renew an insurance policy?',
        'How do insurance claims and servicing work?',
        'Are there insurance benefits bundled with debit cards?',
      ],
      Hindi: [
        'AU Bank द्वारा कौन सी बीमा सेवाएं प्रदान की जाती हैं?',
        'बीमा पॉलिसी का नवीनीकरण कैसे करें?',
        'बीमा क्लेम और सर्विसिंग की प्रक्रिया क्या है?',
        'क्या डेबिट कार्ड के साथ बीमा लाभ मिलते हैं?',
      ],
      Hinglish: [
        'AU Bank kaun si insurance services offer karta hai?',
        'Insurance policy renew kaise kar sakte hain?',
        'Insurance claims aur servicing kaise kaam karti hai?',
        'Kya debit cards ke saath insurance benefits milte hain?',
      ],
    },
  },
  {
    id: 'payments',
    title: 'Payments & Transfers',
    icon: 'ArrowLeftRight',
    description: 'Check NEFT, RTGS, IMPS, UPI, and FASTag payment guides & limits.',
    enabled: true,
    displayOrder: 12,
    localizedLabels: {
      English: 'Payments & Transfers',
      Hindi: 'भुगतान और ट्रांसफर',
      Hinglish: 'Payments & Transfers',
    },
    localizedDescriptions: {
      English: 'Compare NEFT, RTGS, IMPS, UPI, and FASTag features, limits, and fees.',
      Hindi: 'NEFT, RTGS, IMPS, UPI और FASTag के नियम, सीमाएं और शुल्क देखें।',
      Hinglish: 'NEFT, RTGS, IMPS, UPI aur FASTag features, limits aur charges dekhein.',
    },
    localizedQuestions: {
      English: [
        'How does NEFT work?',
        'How does RTGS work?',
        'How does IMPS work?',
        'What is the difference between UPI, IMPS, NEFT, and RTGS?',
        'Where can I find transfer charges?',
      ],
      Hindi: [
        'NEFT कैसे काम करता है?',
        'RTGS कैसे काम करता है?',
        'IMPS कैसे काम करता है?',
        'UPI, IMPS, NEFT और RTGS में क्या अंतर है?',
        'फंड ट्रांसफर शुल्क की जानकारी कहाँ मिलेगी?',
      ],
      Hinglish: [
        'NEFT kaise kaam karta hai?',
        'RTGS kaise kaam karta hai?',
        'IMPS kaise kaam karta hai?',
        'UPI, IMPS, NEFT aur RTGS mein kya difference hai?',
        'Transfer charges kahan check kar sakte hain?',
      ],
    },
  },
  {
    id: 'support',
    title: 'Service Requests',
    icon: 'Headset',
    description: 'Find official support channels, grievance redressal, and lost card help.',
    enabled: true,
    displayOrder: 13,
    localizedLabels: {
      English: 'Service Requests',
      Hindi: 'सेवा अनुरोध',
      Hinglish: 'Service Requests',
    },
    localizedDescriptions: {
      English: 'Get official steps for contact updates, customer care, complaints, and lost cards.',
      Hindi: 'संपर्क विवरण अपडेट, कस्टमर केयर, शिकायत और खोए कार्ड की सहायता जानें।',
      Hinglish: 'Contact update, customer care, complaint aur lost card help ke steps jaanein.',
    },
    localizedQuestions: {
      English: [
        'How can I update my contact details?',
        'How can I contact customer support?',
        'How can I report a lost card?',
        'Where can I raise a complaint?',
      ],
      Hindi: [
        'मैं अपना संपर्क विवरण कैसे अपडेट कर सकता हूँ?',
        'कस्टमर सपोर्ट से संपर्क कैसे करें?',
        'खोए हुए कार्ड की रिपोर्ट कैसे करें?',
        'मैं अपनी शिकायत कहाँ दर्ज कर सकता हूँ?',
      ],
      Hinglish: [
        'Main apni contact details kaise update kar sakta hoon?',
        'Customer support se contact kaise karein?',
        'Lost card kaise report kar sakte hain?',
        'Complaint kahan raise kar sakte hain?',
      ],
    },
  },
  {
    id: 'apply',
    title: 'Apply for Products',
    icon: 'FilePenLine',
    description: 'Informational guidance on official digital application channels via AU 0101 & au.bank.in.',
    enabled: true,
    displayOrder: 14,
    localizedLabels: {
      English: 'Apply for Products',
      Hindi: 'उत्पाद आवेदन मार्गदर्शन',
      Hinglish: 'Apply for Products',
    },
    localizedDescriptions: {
      English: 'Learn official application paths for accounts, cards, loans, and insurance.',
      Hindi: 'खाता, कार्ड, लोन और बीमा के आधिकारिक आवेदन चरणों की जानकारी पाएं।',
      Hinglish: 'Accounts, cards, loans aur insurance apply karne ke official channels jaanein.',
    },
    localizedQuestions: {
      English: [
        'How do I apply for a personal loan on the AU 0101 app?',
        'How can I open an AU Bank savings account online?',
        'How can I apply for an AU Bank credit card?',
        'How can I apply for insurance services online?',
      ],
      Hindi: [
        'AU 0101 ऐप से पर्सनल लोन के लिए आवेदन कैसे करें?',
        'AU Bank सेविंग्स अकाउंट ऑनलाइन कैसे खोलें?',
        'AU Bank क्रेडिट कार्ड के लिए आवेदन कैसे करें?',
        'ऑनलाइन बीमा सेवाओं के लिए आवेदन कैसे करें?',
      ],
      Hinglish: [
        'AU 0101 app se personal loan ke liye apply kaise karein?',
        'AU Bank savings account online kaise open karein?',
        'AU Bank credit card ke liye apply kaise karein?',
        'Insurance services ke liye online apply kaise karein?',
      ],
    },
  },
  {
    id: 'offers',
    title: 'Offers & Benefits',
    icon: 'BadgePercent',
    description: 'Explore AU Bank exclusive offerings, cashback campaigns, and reward points.',
    enabled: true,
    displayOrder: 15,
    localizedLabels: {
      English: 'Offers & Benefits',
      Hindi: 'ऑफर्स और लाभ',
      Hinglish: 'Offers & Benefits',
    },
    localizedDescriptions: {
      English: 'Discover AU exclusive offers, UPI cashback, and reward redemption options.',
      Hindi: 'AU विशेष ऑफर्स, UPI कैशबैक और रिवॉर्ड पॉइंट्स रिडीम विकल्प देखें।',
      Hinglish: 'AU exclusive offerings, UPI cashback aur reward points redemption dekhein.',
    },
    localizedQuestions: {
      English: [
        'What exclusive banking offerings does AU Bank provide?',
        'How do I redeem AU credit card reward points through AU 0101?',
        'What UPI cashback campaigns are offered on AU 0101?',
        'What benefits come with AU Royale and Zenith+ cards?',
      ],
      Hindi: [
        'AU Bank कौन से विशेष बैंकिंग ऑफर्स प्रदान करता है?',
        'AU 0101 ऐप से क्रेडिट कार्ड रिवॉर्ड पॉइंट्स कैसे रिडीम करें?',
        'AU 0101 पर कौन से UPI कैशबैक अभियान उपलब्ध हैं?',
        'AU Royale और Zenith+ कार्ड के प्रमुख लाभ क्या हैं?',
      ],
      Hinglish: [
        'AU Bank kaun se exclusive offerings provide karta hai?',
        'AU 0101 se credit card reward points redeem kaise karein?',
        'AU 0101 par kaun se UPI cashback offers available hain?',
        'AU Royale aur Zenith+ cards ke major benefits kya hain?',
      ],
    },
  },
];

export const VALID_SERVICE_IDS = DEFAULT_BANKING_SERVICES.map((svc) => svc.id);

export function parseEnabledServicesInput(value) {
  if (value === undefined || value === null || value === '') return null;
  if (Array.isArray(value)) {
    const normalized = value
      .map((item) => String(item || '').trim().toLowerCase())
      .filter(Boolean);
    return normalized.length > 0 ? normalized : null;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (!trimmed) return null;
    if (trimmed.startsWith('[')) {
      try {
        const parsed = JSON.parse(trimmed);
        if (Array.isArray(parsed)) {
          return parseEnabledServicesInput(parsed);
        }
      } catch {
        // Fallback to comma-separated list
      }
    }
    const parts = trimmed
      .split(',')
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);
    return parts.length > 0 ? parts : null;
  }
  return null;
}

/**
 * Resolves visible, sorted banking services after applying host allowlists and safe label/order overrides.
 * Never overrides security constraints or introduces ungrounded banking actions.
 */
export function resolveBankingServices({
  enabledServices,
  servicesConfig,
  language = 'English',
} = {}) {
  const allowlist = parseEnabledServicesInput(enabledServices);
  const overrideMap = new Map();

  if (Array.isArray(servicesConfig)) {
    servicesConfig.forEach((entry) => {
      if (entry && typeof entry.id === 'string') {
        overrideMap.set(entry.id.trim().toLowerCase(), entry);
      }
    });
  } else if (servicesConfig && typeof servicesConfig === 'object') {
    Object.entries(servicesConfig).forEach(([key, val]) => {
      if (val && typeof val === 'object') {
        overrideMap.set(key.trim().toLowerCase(), val);
      }
    });
  }

  return DEFAULT_BANKING_SERVICES.map((base) => {
    const override = overrideMap.get(base.id);
    const merged = override
      ? {
          ...base,
          title:
            typeof override.title === 'string' && override.title.trim()
              ? override.title.trim()
              : base.title,
          description:
            typeof override.description === 'string' && override.description.trim()
              ? override.description.trim()
              : base.description,
          enabled:
            typeof override.enabled === 'boolean' ? override.enabled : base.enabled,
          displayOrder:
            Number.isFinite(Number(override.displayOrder))
              ? Number(override.displayOrder)
              : base.displayOrder,
          localizedLabels: {
            ...base.localizedLabels,
            ...(override.localizedLabels && typeof override.localizedLabels === 'object'
              ? override.localizedLabels
              : {}),
          },
          localizedQuestions: {
            ...base.localizedQuestions,
            ...(override.localizedQuestions && typeof override.localizedQuestions === 'object'
              ? override.localizedQuestions
              : {}),
          },
          suggestedQuestions: Array.isArray(override.suggestedQuestions)
            ? override.suggestedQuestions.filter(
                (q) => typeof q === 'string' && q.trim().length > 0
              )
            : base.localizedQuestions.English,
        }
      : {
          ...base,
          suggestedQuestions: base.localizedQuestions.English,
        };

    const allowOrderIdx = allowlist ? allowlist.indexOf(merged.id) : -1;
    const isEnabled = allowlist ? allowOrderIdx !== -1 && merged.enabled !== false : merged.enabled !== false;

    const localizedTitle =
      merged.localizedLabels?.[language] || merged.title;
    const localizedDesc =
      merged.localizedDescriptions?.[language] || merged.description;
    const localizedPromptList =
      (Array.isArray(merged.localizedQuestions?.[language]) &&
        merged.localizedQuestions[language].length > 0 &&
        merged.localizedQuestions[language]) ||
      merged.suggestedQuestions ||
      merged.localizedQuestions.English;

    return {
      ...merged,
      isEnabled,
      effectiveOrder: allowlist && allowOrderIdx !== -1 ? allowOrderIdx : merged.displayOrder,
      displayTitle: localizedTitle,
      displayDescription: localizedDesc,
      displayQuestions: localizedPromptList,
    };
  })
    .filter((svc) => svc.isEnabled)
    .sort((a, b) => a.effectiveOrder - b.effectiveOrder);
}
