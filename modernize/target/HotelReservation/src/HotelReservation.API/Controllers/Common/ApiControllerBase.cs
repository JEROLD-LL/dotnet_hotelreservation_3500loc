using System.Net;
using Microsoft.AspNetCore.Mvc.ViewFeatures;
using Microsoft.Extensions.DependencyInjection;
using HotelReservation.Application.Exceptions;
using HotelReservation.Domain.Entities;
// NEW IMPORTS WILL BE ADDED HERE
using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.AspNetCore.Mvc;

namespace HotelReservation.API.Controllers.Common;

/// <summary>
/// Shared base class for all REST controllers (replaces the legacy HotelController base).
/// Controllers stay thin: they delegate to application services injected via DI.
/// </summary>
[ApiController]
public abstract class ApiControllerBase : Controller
{
    private const string JsonContentType = "application/json";
    private const string LegacyDateFormat = "yyyy-MM-dd";

    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Serializer options carried over from the legacy HotelApiController.JsonSettings:
    /// camelCase property names, string enums, yyyy-MM-dd dates and reference-loop handling (ignore).
    /// </summary>
    private static readonly JsonSerializerOptions JsonSettings = CreateJsonSettings();

    // NEW ATTRIBUTES GO HERE

    /// <summary>
    /// Serializes the value with the legacy JSON settings and returns it as application/json content.
    /// Internal helper only: it is protected (not a public action), so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="value">Object graph to serialize.</param>
    /// <returns>Content result with the serialized JSON body.</returns>
    protected ActionResult JsonNet(object value)
    {
        string json = JsonSerializer.Serialize(value, JsonSettings);
        return Content(json, JsonContentType);
    }

    /// <summary>
    /// Writes the legacy error body {"error": ..., "message": ...} with the supplied HTTP status code.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="status">HTTP status code applied to the response.</param>
    /// <param name="error">Error value placed under the "error" key.</param>
    /// <param name="message">Human-readable message placed under the "message" key.</param>
    /// <returns>JSON content result containing the error body.</returns>
    protected ActionResult ApiError(HttpStatusCode status, string error, string message)
    {
        Response.StatusCode = (int)status;
        Dictionary<string, string> body = new Dictionary<string, string>();
        body.Add("error", error);
        body.Add("message", message);
        return JsonNet(body);
    }

    /// <summary>
    /// Builds the System.Text.Json equivalent of the legacy Newtonsoft settings
    /// (CamelCasePropertyNamesContractResolver, ReferenceLoopHandling.Ignore, StringEnumConverter, DateFormatString yyyy-MM-dd).
    /// </summary>
    private static JsonSerializerOptions CreateJsonSettings()
    {
        var options = new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
            ReferenceHandler = ReferenceHandler.IgnoreCycles
        };
        options.Converters.Add(new JsonStringEnumConverter());
        options.Converters.Add(new LegacyDateConverter());
        return options;
    }

    /// <summary>
    /// Reads a request value by name and returns its Date component.
    /// Legacy behaviour: DateTime.Parse(Request[name]).Date. The value is looked up in the query string, then the
    /// posted form, then cookies (the legacy Request[] collection order; ServerVariables has no ASP.NET Core
    /// equivalent on HttpRequest), so missing or invalid values raise the same parse exceptions as the legacy implementation.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// Form values must be buffered before this call (e.g. via [FromForm] model binding or ReadFormAsync).
    /// </summary>
    /// <param name="name">Name of the query or form value to read.</param>
    /// <returns>The date part of the parsed value.</returns>
    protected DateTime FormDate(string name)
    {
        string? raw = (string?)Request.Query[name] ?? (string?)Request.Form[name] ?? Request.Cookies[name];
        return DateTime.Parse(raw!).Date;
    }

    /// <summary>
    /// Stores the error message in TempData under the "error" key and redirects to the supplied URL
    /// (migrated from the legacy HotelController.RedirectWithError).
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// TempData requires the TempData services to be registered at startup (see Program.cs / ServiceCollectionExtensions).
    /// </summary>
    /// <param name="url">Target URL to redirect to.</param>
    /// <param name="message">Error message stored in TempData["error"].</param>
    /// <returns>Redirect result to the supplied URL.</returns>
    protected ActionResult RedirectWithError(string url, string message)
    {
        TempData["error"] = message;
        return Redirect(url);
    }

    /// <summary>
    /// Reads a named request value and parses it as a 64-bit integer (migrated from legacy HotelController.FormLong).
    /// The legacy Request[name] lookup is mirrored by checking the query string first and then the form body.
    /// Returns null when the value is missing or empty, or when it cannot be parsed as a long.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="name">Name of the request parameter to read.</param>
    /// <returns>The parsed long value, or null when absent or not a valid long.</returns>
    protected long? FormLong(string name)
    {
        string? text = Request.Query[name];
        if (string.IsNullOrEmpty(text))
        {
            text = Request.Form[name];
        }

        if (string.IsNullOrEmpty(text))
        {
            return null;
        }

        if (long.TryParse(text, out long value))
        {
            return value;
        }

        return null;
    }

    /// <summary>
    /// Reads a named request value as a string (migrated from legacy HotelController.Form, which returned Request[name]).
    /// Legacy ASP.NET Request[] indexer order is mirrored: query string first, then posted form, then cookies.
    /// Returns null when the key is absent in all of these collections.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// Form values must be buffered before this call (e.g. via [FromForm] model binding or ReadFormAsync).
    /// </summary>
    /// <param name="name">Name of the request parameter to read.</param>
    /// <returns>The raw string value, or null when the parameter is not present.</returns>
    protected string? Form(string name)
    {
        return (string?)Request.Query[name] ?? (string?)Request.Form[name] ?? Request.Cookies[name];
    }

    /// <summary>
    /// Stores the success message in TempData under the "success" key and redirects to the supplied URL
    /// (migrated from legacy HotelController.RedirectWithSuccess).
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// TempData requires ITempDataDictionaryFactory, registered by AddControllersWithViews in ServiceCollectionExtensions.
    /// </summary>
    /// <param name="url">Target URL to redirect to.</param>
    /// <param name="message">Success message stored in TempData["success"].</param>
    /// <returns>Redirect result to the supplied URL.</returns>
    protected ActionResult RedirectWithSuccess(string url, string message)
    {
        ITempDataDictionary tempData = HttpContext.RequestServices
            .GetRequiredService<ITempDataDictionaryFactory>()
            .GetTempData(HttpContext);
        tempData["success"] = message;
        return Redirect(url);
    }

    /// <summary>
    /// Handles application exceptions raised by a workflow (migrated from legacy HotelController.CatchDesk).
    /// InvalidStateException and ValidationException are converted into the redirect-with-error response
    /// via RedirectWithError(fallbackUrl, ex.Message); any other exception is rethrown unchanged.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="ex">The exception raised by the workflow.</param>
    /// <param name="fallbackUrl">URL to redirect to when the exception is a handled business failure.</param>
    /// <returns>Redirect result carrying the error message for handled exceptions.</returns>
    protected ActionResult CatchDesk(System.Exception ex, string fallbackUrl)
    {
        if (ex is InvalidStateException || ex is ValidationException)
        {
            return RedirectWithError(fallbackUrl, ex.Message);
        }
        throw ex;
    }

    /// <summary>
    /// Runs a reservation state change and maps the outcome to a redirect (migrated from the legacy
    /// FrontDeskController.RunState). The work delegate is executed first; on success the user is redirected to
    /// /reservations/{reservationId} with the success message. InvalidStateException and ValidationException are
    /// handled as business failures and redirect to the same reservation page with the error message. Any other
    /// exception propagates unchanged, exactly as in the legacy implementation.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="reservationId">Reservation identifier used to build the redirect URL.</param>
    /// <param name="work">State change to execute (confirm, cancel, check-in or check-out).</param>
    /// <param name="ok">Success message stored in TempData["success"].</param>
    /// <returns>Redirect result to the reservation page carrying the success or error message.</returns>
    protected ActionResult RunState(long reservationId, Action work, string ok)
    {
        try
        {
            work();
            return RedirectWithSuccess("/reservations/" + reservationId, ok);
        }
        catch (InvalidStateException ex)
        {
            return RedirectWithError("/reservations/" + reservationId, ex.Message);
        }
        catch (ValidationException ex)
        {
            return RedirectWithError("/reservations/" + reservationId, ex.Message);
        }
    }

    /// <summary>
    /// Runs a reservation state change and converts its outcome into the JSON response used by the API
    /// (migrated from the legacy HotelApiController.ApiState). On success the reservation returned by the work
    /// delegate is serialized with JsonNet. ValidationException is a handled failure and returns
    /// ApiError(400, "ValidationException", message); InvalidStateException returns
    /// ApiError(409, "InvalidStateException", message). Any other exception propagates unchanged, as in the legacy code.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="work">Reservation state change to execute (confirm, cancel, check-in or check-out).</param>
    /// <returns>JSON content with the reservation on success, or the mapped error response.</returns>
    protected async Task<ActionResult> ApiState(Func<Task<Reservation>> work)
    {
        try
        {
            Reservation reservation = await work();
            return JsonNet(reservation);
        }
        catch (ValidationException ex)
        {
            return ApiError(HttpStatusCode.BadRequest, "ValidationException", ex.Message);
        }
        catch (InvalidStateException ex)
        {
            return ApiError(HttpStatusCode.Conflict, "InvalidStateException", ex.Message);
        }
    }

    /// <summary>
    /// Async counterpart of <see cref="RunState"/> (migrated from the legacy FrontDeskController.RunState).
    /// Runs an asynchronous reservation state change (for example check-in) and maps the outcome to the same redirect
    /// as the legacy code: on success the user is redirected to /reservations/{reservationId} with the success message;
    /// InvalidStateException and ValidationException are handled as business failures and redirect to the same
    /// reservation page with the error message. Any other exception propagates unchanged.
    /// The work delegate is awaited so the database call is not blocked on a thread.
    /// Internal helper only: it is protected and not an action method, so it does not expose an HTTP endpoint.
    /// </summary>
    /// <param name="reservationId">Reservation identifier used to build the redirect URL.</param>
    /// <param name="work">Asynchronous state change to execute (for example check-in).</param>
    /// <param name="ok">Success message stored in TempData["success"].</param>
    /// <returns>Redirect result to the reservation page carrying the success or error message.</returns>
    protected async Task<ActionResult> RunStateAsync(long reservationId, Func<Task> work, string ok)
    {
        try
        {
            await work();
            return RedirectWithSuccess("/reservations/" + reservationId, ok);
        }
        catch (InvalidStateException ex)
        {
            return RedirectWithError("/reservations/" + reservationId, ex.Message);
        }
        catch (ValidationException ex)
        {
            return RedirectWithError("/reservations/" + reservationId, ex.Message);
        }
    }

    // NEW METHODS GO HERE

    /// <summary>
    /// Writes DateTime values using the legacy "yyyy-MM-dd" format.
    /// </summary>
    private sealed class LegacyDateConverter : JsonConverter<DateTime>
    {
        public override DateTime Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
        {
            string? text = reader.GetString();
            if (text is null || !DateTime.TryParse(text, CultureInfo.InvariantCulture, DateTimeStyles.None, out DateTime value))
            {
                throw new JsonException($"Invalid date value. Expected format {LegacyDateFormat}.");
            }

            return value;
        }

        public override void Write(Utf8JsonWriter writer, DateTime value, JsonSerializerOptions options)
        {
            writer.WriteStringValue(value.ToString(LegacyDateFormat, CultureInfo.InvariantCulture));
        }
    }
}
