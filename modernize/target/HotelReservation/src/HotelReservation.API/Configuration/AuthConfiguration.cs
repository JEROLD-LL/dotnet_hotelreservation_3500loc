// NEW IMPORTS WILL BE ADDED HERE
using System.Security.Claims;
using System.Text;
using HotelReservation.API.Models.Responses;
using HotelReservation.API.Options;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;
using Microsoft.IdentityModel.Tokens;

namespace HotelReservation.API.Configuration;

/// <summary>
/// JWT Bearer authentication setup (Microsoft.AspNetCore.Authentication.JwtBearer 9.0.5).
/// Replaces the legacy ASP.NET session-based login gate.
/// </summary>
public static class AuthConfiguration
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Registers JWT options (validated at startup) and the JWT Bearer authentication scheme.
    /// </summary>
    public static IServiceCollection AddJwtAuthentication(this IServiceCollection services)
    {
        ArgumentNullException.ThrowIfNull(services);

        services.AddOptions<JwtOptions>()
            .BindConfiguration(JwtOptions.SectionName)
            .ValidateDataAnnotations()
            .ValidateOnStart();

        services.AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
            .AddJwtBearer();

        services.AddOptions<JwtBearerOptions>(JwtBearerDefaults.AuthenticationScheme)
            .Configure<IOptions<JwtOptions>>((bearerOptions, jwtOptions) =>
                ConfigureBearerOptions(bearerOptions, jwtOptions.Value));

        services.AddAuthorization();

        return services;
    }

    private static void ConfigureBearerOptions(JwtBearerOptions bearerOptions, JwtOptions jwtOptions)
    {
        bearerOptions.TokenValidationParameters = new TokenValidationParameters
        {
            ValidateIssuer = true,
            ValidIssuer = jwtOptions.Issuer,
            ValidateAudience = true,
            ValidAudience = jwtOptions.Audience,
            ValidateIssuerSigningKey = true,
            IssuerSigningKey = new SymmetricSecurityKey(Encoding.UTF8.GetBytes(jwtOptions.SigningKey)),
            ValidateLifetime = true,
            ClockSkew = TimeSpan.FromSeconds(jwtOptions.ClockSkewSeconds),
            NameClaimType = ClaimTypes.Name,
            RoleClaimType = ClaimTypes.Role
        };

        bearerOptions.Events = new JwtBearerEvents
        {
            OnChallenge = WriteUnauthorizedResponseAsync
        };
    }

    private static async Task WriteUnauthorizedResponseAsync(JwtBearerChallengeContext context)
    {
        context.HandleResponse();
        context.Response.StatusCode = StatusCodes.Status401Unauthorized;
        await context.Response.WriteAsJsonAsync(
            new ApiErrorResponse("unauthorized", "Authentication is required."));
    }

    // NEW METHODS GO HERE
}
