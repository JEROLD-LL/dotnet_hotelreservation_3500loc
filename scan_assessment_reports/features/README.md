# Feature specs

## Features in this project

<!-- features:start -->
_Generated from `features.json` by `feature_facts features` / `status`. Change the MCM or `snapshot-map.json`, not this table._

| Feature | Screens | Depends on | Grouped by | Effort | Images | Spec |
|---|---|---|---|---|---|---|
| F01-platform | AuthMvcTest, AuthServiceTest, CanonicalValidatorsTest, CanonicalWorkflowTest, LoginInterceptorTest, ReservationStateMachineTest, TestHarness, HotelController, HotelDbContext, Guest, InvoiceLineItem, Payment, RatePlan, Reservation, Room, RoomType, StatusCodec, InvalidStateException, ValidationException, HotelApp, BookingRepositories, AuthService, FrontDeskWorkflowFacade, DeskExceptionFilter, LoginGateFilter | none | override, platform | XL | 0 | not written |
| F02-authentication | LoginController, User | F01 | authentication, support | XS | 0 | not written |
| F03-admin-controller | AdminController, FrontDeskController, HomeController, HotelApiController, InvoiceListController, Invoice, PricingBreakdown, SeasonalRate, InvoicePdfGenerator, MasterRepositories, AvailabilityService, BillingService, BusinessDateService, CanonicalValidators, CheckInService, MasterDataService, OperationAuditLog, PricingEngine, ReservationService, ReservationStateMachine | F01, F02 | affinity, support | XL | 0 | not written |
| F04-global-asax | RouteConfig, ConnectionSettings, SchemaBootstrap, Global.asax | F02 | affinity, support | S | 0 | not written |
| F05-user-admin-controller | UserAdminController | F01, F02 | affinity | XS | 0 | not written |
| F06-help-controller | HelpController | F02 | affinity | XS | 0 | not written |

**Order:** F01, F02, F03, F04, F05, F06 (every feature comes after the features it depends on). **Next:** `/feature-spec F01-platform`.

**Snapshots:** 0 images: 0 matched by file name, 0 by file-name words (not yet confirmed), 0 mapped after looking, 0 unmatched.
<!-- features:end -->
