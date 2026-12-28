using System.Text.Json;
using HotelReservation.API.Models.Responses;
using Xunit;

namespace HotelReservation.API.Tests.Models;

public sealed class AdminUserListResponseTests
{
    [Fact]
    public void AdminUserListResponse_Json_UsesItemsAndRolesWithCamelCaseUserFields()
    {
        var response = new AdminUserListResponse(
            new[] { new AdminUserResponse(1, "admin", "System Administrator", "ADMIN", true) },
            new[] { "ADMIN", "MANAGER", "USER" });

        var json = JsonSerializer.SerializeToElement(response, new JsonSerializerOptions(JsonSerializerDefaults.Web));

        var item = json.GetProperty("items")[0];
        Assert.Equal(1, item.GetProperty("userId").GetInt32());
        Assert.Equal("admin", item.GetProperty("username").GetString());
        Assert.Equal("System Administrator", item.GetProperty("displayName").GetString());
        Assert.Equal("ADMIN", item.GetProperty("userRole").GetString());
        Assert.True(item.GetProperty("active").GetBoolean());
        Assert.Equal(5, item.EnumerateObject().Count());
        Assert.Equal(3, json.GetProperty("roles").GetArrayLength());
    }

    [Fact]
    public void AdminUserResponse_DoesNotExposePasswordHash()
    {
        Assert.DoesNotContain(typeof(AdminUserResponse).GetProperties(),
            p => p.Name.Contains("Password", StringComparison.OrdinalIgnoreCase));
    }

    [Fact]
    public void AdminUserResponse_Equality_ComparesByValue()
    {
        Assert.Equal(new AdminUserResponse(1, "a", "A", "USER", true), new AdminUserResponse(1, "a", "A", "USER", true));
        Assert.NotEqual(new AdminUserResponse(1, "a", "A", "USER", true), new AdminUserResponse(1, "a", "A", "USER", false));
    }

    [Fact]
    public void AdminUserListErrorResponse_Json_UsesMessageOnly()
    {
        var json = JsonSerializer.SerializeToElement(new AdminUserListErrorResponse("boom"), new JsonSerializerOptions(JsonSerializerDefaults.Web));

        Assert.Equal("boom", json.GetProperty("message").GetString());
        Assert.Single(json.EnumerateObject());
    }
}
