export const tourSteps = [
  {
    id: "T01",
    title: { en: "Product overview", fa: "نمای کلی محصول" },
    body: {
      en: "The overview introduces the workbench through Orders, Customers, and Order facts. Ask: what does this demo help me understand? Start with Orders, then follow its connections to see how a source object relates to a modeled outcome. A persistent synthetic-data badge marks the demo boundary throughout.",
      fa: "نمای کلی، محیط را با Orders، Customers و Order facts معرفی می‌کند. پرسش: این دمو چه چیزی را روشن می‌کند؟ از Orders شروع کنید و اتصال‌هایش را دنبال کنید تا رابطهٔ شیء مبدأ با خروجی مدل‌شده را ببینید. نشان دائمی دادهٔ ساختگی محدودهٔ دمو را یادآوری می‌کند."
    },
    page: "overview",
    target: "overview"
  },
  {
    id: "T02",
    title: { en: "Find an object", fa: "یافتن یک شیء" },
    body: {
      en: "The explorer searches the demo catalog by object name and type. Ask: where should I begin when I know only a table or mapping name? Search for Orders, open the result, and use its details to jump into the mapping or lineage that explains its role.",
      fa: "کاوشگر، کاتالوگ دمو را با نام و نوع شیء جست‌وجو می‌کند. پرسش: اگر فقط نام جدول یا نگاشت را بدانم، از کجا شروع کنم؟ Orders را جست‌وجو کنید، نتیجه را باز کنید و از جزئیات آن به نگاشت یا تبار مرتبط بروید."
    },
    page: "explorer",
    target: "object-search"
  },
  {
    id: "T03",
    title: { en: "Native representation", fa: "نمایش بومی" },
    body: {
      en: "The native representation presents a mapping in ODI-oriented terms. Ask: how would an ODI practitioner recognize this flow? Select the native tab, then trace the source, transformation, and target to connect the diagram with familiar ODI concepts and terminology.",
      fa: "نمایش بومی، نگاشت را با اصطلاحات ODI ارائه می‌کند. پرسش: متخصص ODI چطور این جریان را می‌شناسد؟ زبانهٔ بومی را انتخاب کنید و مبدأ، تبدیل و مقصد را دنبال کنید تا نمودار را به مفاهیم و واژگان آشنای ODI پیوند دهید."
    },
    page: "mapping",
    target: "representation-tabs",
    action: "native"
  },
  {
    id: "T04",
    title: { en: "Read the mapping graph", fa: "خواندن گراف نگاشت" },
    body: {
      en: "The graph canvas shows how mapping components connect from input to output. Ask: which path turns source data into the target? Follow the Orders source through each transformation to the destination, then select a node to inspect the role it plays in that path.",
      fa: "بوم گراف اتصال اجزای نگاشت را از ورودی تا خروجی نشان می‌دهد. پرسش: کدام مسیر دادهٔ مبدأ را به مقصد تبدیل می‌کند؟ Orders را از مبدأ، از میان تبدیل‌ها تا مقصد دنبال کنید؛ سپس یک گره را برای دیدن نقش آن در مسیر انتخاب کنید."
    },
    page: "mapping",
    target: "graph-canvas",
    action: "native"
  },
  {
    id: "T05",
    title: { en: "Canonical semantics", fa: "معنای استاندارد" },
    body: {
      en: "The semantic representation exposes canonical meaning: named operations, ordered inputs, expressions, quality checks, and evidence. Ask: what does each mapping step mean independent of its ODI presentation? Select this tab and inspect an operation’s inputs and expression, then review its associated quality and evidence details.",
      fa: "نمایش معنایی، معنا را با عملیات نام‌دار، ورودی‌های مرتب، عبارت‌ها، کنترل‌های کیفیت و شواهد نشان می‌دهد. پرسش: هر گام نگاشت، مستقل از ارائهٔ ODI، چه معنایی دارد؟ این زبانه را باز کنید، ورودی‌ها و عبارت یک عملیات را ببینید و کیفیت و شواهد مرتبطش را بررسی کنید."
    },
    page: "mapping",
    target: "representation-tabs",
    action: "standard"
  },
  {
    id: "T06",
    title: { en: "Compare representations", fa: "مقایسهٔ نمایش‌ها" },
    body: {
      en: "Compare stacks the full ODI graph above the semantic graph and keeps selection shared. Ask: how does an ODI component correspond to its canonical meaning? Select Compare, click a node in either graph, and inspect the matching selection in the other graph to follow the correspondence.",
      fa: "حالت مقایسه، گراف کامل ODI را بالای گراف معنایی می‌چیند و انتخاب را میان آن‌ها مشترک نگه می‌دارد. پرسش: هر جزء ODI با کدام معنای استاندارد متناظر است؟ Compare را انتخاب کنید، گره‌ای را در یکی از گراف‌ها بزنید و مورد متناظر را در گراف دیگر دنبال کنید."
    },
    page: "mapping",
    target: "representation-tabs",
    action: "compare"
  },
  {
    id: "T07",
    title: { en: "Inspect an expression", fa: "بررسی عبارت" },
    body: {
      en: "The expression inspector shows a transformation formula and the columns it references. Ask: what value is this mapping calculating? Open the expression and compare a + b, which adds the values, with a * b, which multiplies them; the operator changes the result’s meaning.",
      fa: "بازرس عبارت، فرمول تبدیل و ستون‌های ارجاع‌شده را نشان می‌دهد. پرسش: این نگاشت چه مقداری محاسبه می‌کند؟ عبارت را باز کنید و a + b را که جمع می‌کند با a * b که ضرب می‌کند مقایسه کنید؛ عملگر معنای نتیجه را عوض می‌کند."
    },
    page: "mapping",
    target: "expression-inspector",
    action: "expression"
  },
  {
    id: "T08",
    title: { en: "Follow calculation order", fa: "دنبال‌کردن ترتیب محاسبه" },
    body: {
      en: "The expression tree breaks the sample calculation into its evaluation structure. Ask: how is an order amount formed? Follow (quantity + adjustment) * unit_price: quantity and adjustment are added first, then multiplied by unit_price. The adjustment input is shown as a missing binding, highlighting a concrete item to resolve.",
      fa: "درخت عبارت، ساختار محاسبهٔ نمونه را باز می‌کند. پرسش: مبلغ سفارش چگونه ساخته می‌شود؟ (quantity + adjustment) * unit_price را دنبال کنید: ابتدا quantity و adjustment جمع می‌شوند و سپس حاصل در unit_price ضرب می‌شود. ورودی adjustment اتصال ندارد و موردی مشخص برای رفع است."
    },
    page: "mapping",
    target: "expression-tree",
    action: "expression"
  },
  {
    id: "T09",
    title: { en: "Explore lineage", fa: "بررسی تبار داده" },
    body: {
      en: "Lineage controls reveal upstream inputs and downstream dependencies around an object. Ask: what feeds this table, and what might rely on it? Select Orders, switch direction, and expand the depth to explore the modeled path. The graph reflects sample relationships, not a live scan or runtime movement proof.",
      fa: "کنترل‌های تبار، ورودی‌های بالادستی و وابستگی‌های پایین‌دستی یک شیء را آشکار می‌کنند. پرسش: چه چیزی به این جدول داده می‌دهد و چه چیزی ممکن است به آن وابسته باشد؟ Orders را انتخاب کنید، جهت را عوض کنید و عمق را افزایش دهید. گراف نمونه است، نه اسکن زنده یا اثبات اجرای مسیر."
    },
    page: "lineage",
    target: "lineage-controls"
  },
  {
    id: "T10",
    title: { en: "Review possible impact", fa: "بررسی اثر احتمالی" },
    body: {
      en: "The impact panel lists modeled objects that may depend downstream on the selection. Ask: which areas should I examine before changing this object? Select Orders and review the listed dependents to form a focused review checklist. These are possible dependencies, not proof of active consumers or the actual effect of a production change.",
      fa: "پنل اثر، اشیای مدل‌شده‌ای را فهرست می‌کند که ممکن است در پایین‌دست به انتخاب وابسته باشند. پرسش: پیش از تغییر این شیء، کدام بخش‌ها را بررسی کنم؟ Orders را انتخاب و وابستگان فهرست‌شده را به چک‌لیست بازبینی تبدیل کنید. این وابستگی‌های احتمالی‌اند، نه اثبات مصرف‌کنندهٔ فعال یا اثر واقعی تغییر عملیاتی."
    },
    page: "lineage",
    target: "impact-panel",
    action: "impact"
  },
  {
    id: "T11",
    title: { en: "Inspect physical context", fa: "بررسی بستر فیزیکی" },
    body: {
      en: "The physical context selector shows the design and connection role associated with the mapping’s modeled execution context. Ask: where is this mapping configured to run? Choose a physical context and inspect its settings to see how logical mapping steps relate to a particular execution design.",
      fa: "انتخاب‌گر بستر فیزیکی، طراحی و نقش اتصال مرتبط با زمینهٔ اجرای مدل‌شدهٔ نگاشت را نشان می‌دهد. پرسش: این نگاشت برای اجرا در کجا پیکربندی شده است؟ یک زمینهٔ فیزیکی انتخاب کنید و تنظیماتش را ببینید تا ارتباط گام‌های منطقی با طراحی اجرا روشن شود."
    },
    page: "mapping",
    target: "context-selector",
    action: "physical"
  },
  {
    id: "T12",
    title: { en: "Read workflow structure", fa: "خواندن ساختار گردش‌کار" },
    body: {
      en: "The workflow canvas lays out tasks and their orchestration order. Ask: which steps belong to this process, and what follows what? Trace the connectors from the opening task through the mapping step to the next task to understand the process structure at a glance.",
      fa: "بوم گردش‌کار، وظایف و ترتیب هماهنگی آن‌ها را نشان می‌دهد. پرسش: کدام گام‌ها جزو این فرایندند و ترتیبشان چیست؟ اتصال‌ها را از وظیفهٔ آغازین، از گام نگاشت تا وظیفهٔ بعدی دنبال کنید تا ساختار فرایند را یک‌جا ببینید."
    },
    page: "workflows",
    target: "workflow-canvas"
  },
  {
    id: "T13",
    title: { en: "Browse artifacts", fa: "مرور مصنوعات" },
    body: {
      en: "The artifact panel gathers supporting materials associated with the demo objects. Ask: what documentation or reference helps explain this mapping? Open an artifact beside the relevant object and use its notes to add context to your review. Artifacts are sample materials, not independently verified production evidence.",
      fa: "پنل مصنوعات منابع پشتیبان مرتبط با اشیای دمو را گرد می‌آورد. پرسش: چه مستند یا مرجعی این نگاشت را توضیح می‌دهد؟ مصنوع کنار شیء مرتبط را باز کنید و از یادداشت‌هایش برای تکمیل بررسی کمک بگیرید. این منابع نمونه‌اند، نه شواهد عملیاتیِ راستی‌آزمایی‌شده."
    },
    page: "artifacts",
    target: "artifact-panel"
  },
  {
    id: "T14",
    title: { en: "Review quality evidence", fa: "بررسی شواهد کیفیت" },
    body: {
      en: "The quality matrix organizes checks, their supporting evidence, and review status by object or criterion. Ask: which checks are documented, and which still need review? Open a row and compare its evidence with its status. Evidence coverage and review completion are independent; a status is not a runtime result.",
      fa: "ماتریس کیفیت، کنترل‌ها، شواهد پشتیبان و وضعیت بازبینی را بر اساس شیء یا معیار مرتب می‌کند. پرسش: کدام کنترل‌ها مستندند و کدام هنوز بررسی می‌خواهند؟ یک ردیف را باز کنید و مدرک را با وضعیت مقایسه کنید. پوشش مدرک و تکمیل بازبینی مستقل‌اند؛ وضعیت نتیجهٔ اجرا نیست."
    },
    page: "quality",
    target: "quality-matrix"
  },
  {
    id: "T15",
    title: { en: "Understand snapshot scope", fa: "شناخت دامنهٔ تصویر" },
    body: {
      en: "Snapshot information describes the source and capture context of the displayed example. Ask: what does this snapshot represent, and how should I interpret its scope? Review the snapshot details before comparing objects, so your conclusions match the context and coverage stated for the demo data.",
      fa: "اطلاعات تصویر، منشأ و زمینهٔ ثبت مثال نمایشی را شرح می‌دهد. پرسش: این تصویر نمایندهٔ چیست و دامنه‌اش را چطور تفسیر کنم؟ پیش از مقایسهٔ اشیا، جزئیات تصویر را مرور کنید تا نتیجه‌گیری با زمینه و پوشش اعلام‌شدهٔ دادهٔ دمو سازگار باشد."
    },
    page: "overview",
    target: "snapshot-info"
  },
  {
    id: "T16",
    title: { en: "Share feedback", fa: "ارسال بازخورد" },
    body: {
      en: "The feedback panel captures questions and observations about the product demo. Ask: what should the team clarify or improve? Choose the relevant page or object, describe what you expected to find, and note what would make the explanation more useful for your ODI review.",
      fa: "پنل بازخورد پرسش‌ها و نکته‌های شما دربارهٔ دموی محصول را ثبت می‌کند. پرسش: چه چیزی باید روشن‌تر یا بهتر شود؟ صفحه یا شیء مرتبط را مشخص کنید، بنویسید انتظار داشتید چه ببینید و چه توضیحی بررسی ODI را برایتان مفیدتر می‌کند."
    },
    page: "help",
    target: "feedback-panel"
  }
];
