// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.API.Models.Responses;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

namespace HotelReservation.API.Extensions;

/// <summary>
/// Configures the HTTP request pipeline: exception handling, Swagger, authentication, authorization and routing.
/// </summary>
public static class ApplicationBuilderExtensions
{
    // NEW CONSTANTS GO HERE

    private const string UnhandledExceptionLoggerCategory = "HotelReservation.API.UnhandledExceptions";

    /// <summary>
    /// Adds the API middleware pipeline in the required order.
    /// </summary>
    public static WebApplication UseApiPipeline(this WebApplication app)
    {
        ArgumentNullException.ThrowIfNull(app);

        app.UseExceptionHandler(errorApp => errorApp.Run(WriteInternalServerErrorAsync));

        if (app.Configuration.GetValue<bool>("Swagger:Enabled"))
        {
            app.UseSwagger();
            app.UseSwaggerUI();
        }

        app.UseAuthentication();
        app.UseAuthorization();
        app.MapControllers();

        return app;
    }

    private static async Task WriteInternalServerErrorAsync(HttpContext context)
    {
        var logger = context.RequestServices
            .GetRequiredService<ILoggerFactory>()
            .CreateLogger(UnhandledExceptionLoggerCategory);

        var exception = context.Features.Get<IExceptionHandlerFeature>()?.Error;
        logger.LogError(exception, "Unhandled exception for {Method} {Path}", context.Request.Method, context.Request.Path);

        context.Response.StatusCode = StatusCodes.Status500InternalServerError;
        await context.Response.WriteAsJsonAsync(
            new ApiErrorResponse("internal_server_error", "An unexpected error occurred."));
    }

    // NEW METHODS GO HERE
}
