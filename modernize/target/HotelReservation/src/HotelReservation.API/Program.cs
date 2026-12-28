// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Extensions;

var builder = WebApplication.CreateBuilder(args);

// NEW SERVICE REGISTRATIONS GO HERE
builder.Services.AddApiServices(builder.Configuration);

var app = builder.Build();

// NEW MIDDLEWARE GO HERE
app.UseApiPipeline();

app.Run();

/// <summary>
/// Exposes the implicit entry point class for WebApplicationFactory-based integration tests.
/// </summary>
public partial class Program;
