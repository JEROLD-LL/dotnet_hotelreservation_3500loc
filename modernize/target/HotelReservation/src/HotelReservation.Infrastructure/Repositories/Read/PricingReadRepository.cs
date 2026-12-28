// NEW IMPORTS WILL BE ADDED HERE
using Dapper;
using HotelReservation.Application.Pricing;
using HotelReservation.Domain.Entities;
using HotelReservation.Infrastructure.Configuration;

namespace HotelReservation.Infrastructure.Repositories.Read;

/// <summary>
/// Dapper read repository for room type, rate plan and seasonal rate lookups.
/// SELECT queries only; writes are handled by EF Core write repositories.
/// </summary>
public sealed class PricingReadRepository : IPricingReadRepository
{
    // NEW CONSTANTS GO HERE

    /// <summary>
    /// Equivalent of legacy <c>db.SeasonalRates.Include("RoomType").Where(RoomTypeId == @roomTypeId).OrderBy(StartDate)</c>.
    /// The RoomType columns are selected first so that <c>splitOn</c> can use the SeasonalRateId column,
    /// which is unique to the SeasonalRate segment.
    /// </summary>
    private const string FindSeasonalRatesByRoomTypeIdSql = """
        SELECT rt.room_type_id AS RoomTypeId,
               rt.name AS Name,
               rt.description AS Description,
               rt.capacity AS Capacity,
               rt.base_rate AS BaseRate,
               sr.seasonal_rate_id AS SeasonalRateId,
               sr.room_type_id AS RoomTypeId,
               sr.start_date AS StartDate,
               sr.end_date AS EndDate,
               sr.rate_multiplier AS RateMultiplier
        FROM dbo.SeasonalRate AS sr
        INNER JOIN dbo.RoomType AS rt ON rt.room_type_id = sr.room_type_id
        WHERE sr.room_type_id = @RoomTypeId
        ORDER BY sr.start_date;
        """;

    /// <summary>
    /// Equivalent of legacy <c>db.RatePlans.Include("RoomType").Where(RoomTypeId == @roomTypeId).OrderBy(RatePlanId)</c>.
    /// The RoomType columns are selected first so that <c>splitOn</c> can use the RatePlanId column,
    /// which is unique to the RatePlan segment.
    /// </summary>
    private const string FindRatePlansByRoomTypeIdSql = """
        SELECT rt.room_type_id AS RoomTypeId,
               rt.name AS Name,
               rt.description AS Description,
               rt.capacity AS Capacity,
               rt.base_rate AS BaseRate,
               rp.rate_plan_id AS RatePlanId,
               rp.room_type_id AS RoomTypeId,
               rp.name AS Name,
               rp.description AS Description,
               rp.discount_percentage AS DiscountPercentage
        FROM dbo.RatePlan AS rp
        INNER JOIN dbo.RoomType AS rt ON rt.room_type_id = rp.room_type_id
        WHERE rp.room_type_id = @RoomTypeId
        ORDER BY rp.rate_plan_id;
        """;

    /// <summary>
    /// Equivalent of legacy <c>db.SeasonalRates.Include("RoomType").OrderBy(s => s.StartDate)</c> (no room type filter).
    /// The RoomType columns are selected first so that <c>splitOn</c> can use the SeasonalRateId column,
    /// which is unique to the SeasonalRate segment.
    /// </summary>
    private const string FindAllSeasonalRatesSql = """
        SELECT rt.room_type_id AS RoomTypeId,
               rt.name AS Name,
               rt.description AS Description,
               rt.capacity AS Capacity,
               rt.base_rate AS BaseRate,
               sr.seasonal_rate_id AS SeasonalRateId,
               sr.room_type_id AS RoomTypeId,
               sr.start_date AS StartDate,
               sr.end_date AS EndDate,
               sr.rate_multiplier AS RateMultiplier
        FROM dbo.SeasonalRate AS sr
        INNER JOIN dbo.RoomType AS rt ON rt.room_type_id = sr.room_type_id
        ORDER BY sr.start_date;
        """;

    // NEW ATTRIBUTES GO HERE

    private readonly IConnectionFactory _connectionFactory;

    /// <summary>
    /// Initializes the repository with the connection factory.
    /// </summary>
    /// <param name="connectionFactory">Factory that creates SQL Server connections.</param>
    public PricingReadRepository(IConnectionFactory connectionFactory)
    {
        _connectionFactory = connectionFactory ?? throw new ArgumentNullException(nameof(connectionFactory));
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<RatePlan>> FindRatePlansByRoomTypeIdAsync(
        long roomTypeId,
        CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindRatePlansByRoomTypeIdSql,
            new { RoomTypeId = roomTypeId },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        var ratePlans = await connection.QueryAsync<RoomType, RatePlan, RatePlan>(
            command,
            (roomType, ratePlan) =>
            {
                // Equivalent of EF Include("RoomType"): attach the loaded room type to the rate plan.
                ratePlan.RoomType = roomType;
                return ratePlan;
            },
            splitOn: "RatePlanId");

        return ratePlans.ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<SeasonalRate>> FindSeasonalRatesByRoomTypeIdAsync(
        long roomTypeId,
        CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindSeasonalRatesByRoomTypeIdSql,
            new { RoomTypeId = roomTypeId },
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        var seasonalRates = await connection.QueryAsync<RoomType, SeasonalRate, SeasonalRate>(
            command,
            (roomType, seasonalRate) =>
            {
                // Equivalent of EF Include("RoomType"): attach the loaded room type to the seasonal rate.
                seasonalRate.RoomType = roomType;
                return seasonalRate;
            },
            splitOn: "SeasonalRateId");

        return seasonalRates.ToList();
    }

    /// <inheritdoc />
    public async Task<IReadOnlyList<SeasonalRate>> FindAllSeasonalRatesAsync(CancellationToken cancellationToken)
    {
        var command = new CommandDefinition(
            FindAllSeasonalRatesSql,
            cancellationToken: cancellationToken);

        await using var connection = _connectionFactory.CreateConnection();
        await connection.OpenAsync(cancellationToken);

        var seasonalRates = await connection.QueryAsync<RoomType, SeasonalRate, SeasonalRate>(
            command,
            (roomType, seasonalRate) =>
            {
                // Equivalent of EF Include("RoomType"): attach the loaded room type to the seasonal rate.
                seasonalRate.RoomType = roomType;
                return seasonalRate;
            },
            splitOn: "SeasonalRateId");

        return seasonalRates.ToList();
    }

    // NEW METHODS GO HERE
}
