using Xunit;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Text;
using HotelReservation.API.Models.Responses;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Microsoft.IdentityModel.Tokens;

namespace HotelReservation.IntegrationTests.Database;

public sealed class DatabaseModelMappingEndpointTests : IClassFixture<DatabaseModelMappingEndpointTests.ApiFactory>
{
    private const string SigningKey = "integration-test-signing-key-0123456789";
    private const string Issuer = "test-issuer";
    private const string Audience = "test-audience";

    public sealed class ApiFactory : WebApplicationFactory<Program>
    {
        protected override void ConfigureWebHost(IWebHostBuilder builder)
        {
            builder.UseEnvironment("Testing");
            // Program.cs resolves the database connection string while building the host, before ConfigureAppConfiguration
            // overrides are applied, so the dummy value is supplied as a host setting. No connection is ever opened.
            builder.UseSetting("ConnectionStrings:DefaultConnection", "Server=unit-test;Database=HotelReservation;Trusted_Connection=True;");
            builder.ConfigureAppConfiguration((_, config) =>
                config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Jwt:Issuer"] = Issuer,
                    ["Jwt:Audience"] = Audience,
                    ["Jwt:SigningKey"] = SigningKey,
                    ["Swagger:Enabled"] = "false"
                }));
        }
    }

    private readonly ApiFactory _factory;

    public DatabaseModelMappingEndpointTests(ApiFactory factory) => _factory = factory;

    private static string CreateToken(DateTime? expires = null)
    {
        var credentials = new SigningCredentials(
            new SymmetricSecurityKey(Encoding.UTF8.GetBytes(SigningKey)),
            SecurityAlgorithms.HmacSha256);
        var token = new JwtSecurityToken(
            Issuer,
            Audience,
            [new Claim(ClaimTypes.Name, "staff")],
            notBefore: DateTime.UtcNow.AddMinutes(-10),
            expires: expires ?? DateTime.UtcNow.AddMinutes(10),
            signingCredentials: credentials);
        return new JwtSecurityTokenHandler().WriteToken(token);
    }

    [Fact]
    public async Task GetModelMapping_NoToken_ReturnsUnauthorizedWithErrorBody()
    {
        using var client = _factory.CreateClient();

        var response = await client.GetAsync("/database/model-mapping");

        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
        var body = await response.Content.ReadFromJsonAsync<ApiErrorResponse>();
        Assert.Equal("unauthorized", body!.Error);
    }

    [Fact]
    public async Task GetModelMapping_ExpiredToken_ReturnsUnauthorized()
    {
        using var client = _factory.CreateClient();
        client.DefaultRequestHeaders.Authorization =
            new AuthenticationHeaderValue("Bearer", CreateToken(DateTime.UtcNow.AddMinutes(-5)));

        var response = await client.GetAsync("/database/model-mapping");

        Assert.Equal(HttpStatusCode.Unauthorized, response.StatusCode);
    }

    [Fact]
    public async Task GetModelMapping_ValidToken_ReturnsLegacyModelMapping()
    {
        using var client = _factory.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", CreateToken());

        var response = await client.GetAsync("/database/model-mapping");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var body = await response.Content.ReadFromJsonAsync<DatabaseModelMappingResponse>();
        Assert.Equal(["PluralizingTableNameConvention"], body!.RemovedConventions);
        Assert.Equal("User", Assert.Single(body.TableNames).TableName);
        Assert.Equal("Version", Assert.Single(body.ConcurrencyTokens).Property);
        Assert.Equal(2, body.Relationships.Count);
    }
}
