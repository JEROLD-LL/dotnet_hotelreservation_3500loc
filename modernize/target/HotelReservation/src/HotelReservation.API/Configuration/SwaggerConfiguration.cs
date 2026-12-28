// NEW IMPORTS WILL BE ADDED HERE
using Microsoft.AspNetCore.Mvc.Controllers;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.OpenApi.Models;
using Swashbuckle.AspNetCore.SwaggerGen;

namespace HotelReservation.API.Configuration;

/// <summary>
/// Swagger/OpenAPI setup (Swashbuckle.AspNetCore 6.5.0 on top of ASP.NET Core 9 endpoint metadata).
/// </summary>
public static class SwaggerConfiguration
{
    // NEW CONSTANTS GO HERE

    /// <summary>Name of the JWT bearer security scheme shown in Swagger UI.</summary>
    public const string BearerSchemeName = "bearerAuth";

    /// <summary>
    /// Registers the OpenAPI document generator and the bearer security definition.
    /// Document title and version are read from the <c>Swagger</c> configuration section.
    /// </summary>
    public static IServiceCollection AddSwaggerDocumentation(this IServiceCollection services, IConfiguration configuration)
    {
        ArgumentNullException.ThrowIfNull(services);
        ArgumentNullException.ThrowIfNull(configuration);

        var title = configuration["Swagger:Title"] ?? "HotelReservation API";
        var version = configuration["Swagger:Version"] ?? "v1";

        services.AddEndpointsApiExplorer();
        services.AddSwaggerGen(options =>
        {
            options.SwaggerDoc(version, new OpenApiInfo
            {
                Title = title,
                Version = version
            });

            options.AddSecurityDefinition(BearerSchemeName, new OpenApiSecurityScheme
            {
                Name = "Authorization",
                Description = "JWT Bearer token. Example: Bearer {token}",
                In = ParameterLocation.Header,
                Type = SecuritySchemeType.Http,
                Scheme = "bearer",
                BearerFormat = "JWT"
            });

            options.AddSecurityRequirement(new OpenApiSecurityRequirement
            {
                {
                    new OpenApiSecurityScheme
                    {
                        Reference = new OpenApiReference
                        {
                            Type = ReferenceType.SecurityScheme,
                            Id = BearerSchemeName
                        }
                    },
                    Array.Empty<string>()
                }
            });

            // Operation ids follow the camelCase action name, e.g. getDatabaseModelMapping.
            options.CustomOperationIds(apiDescription =>
                apiDescription.ActionDescriptor is ControllerActionDescriptor action
                    ? ToCamelCase(action.ActionName)
                    : null);
        });

        return services;
    }

    private static string ToCamelCase(string value) =>
        string.IsNullOrEmpty(value) ? value : char.ToLowerInvariant(value[0]) + value[1..];

    // NEW METHODS GO HERE
}
