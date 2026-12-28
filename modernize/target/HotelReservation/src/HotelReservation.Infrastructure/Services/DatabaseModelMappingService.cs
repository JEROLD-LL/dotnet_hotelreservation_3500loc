// NEW IMPORTS WILL BE ADDED HERE
using HotelReservation.Application.Common.Interfaces;
using HotelReservation.Application.DTOs;

namespace HotelReservation.Infrastructure.Services;

/// <summary>
/// Describes the EF model mapping configured by the legacy
/// <c>HotelDbContext.OnModelCreating(DbModelBuilder)</c> method.
/// Read-only: it neither touches the database nor modifies the model.
/// </summary>
public sealed class DatabaseModelMappingService : IDatabaseModelMappingService
{
    // NEW CONSTANTS GO HERE

    // Legacy: modelBuilder.Conventions.Remove<PluralizingTableNameConvention>()
    private const string RemovedConvention = "PluralizingTableNameConvention";

    // Legacy: modelBuilder.Entity<User>().ToTable("User")
    private const string UserEntity = "User";
    private const string UserTableName = "User";

    // Legacy: modelBuilder.Entity<Reservation>().Property(r => r.Version).IsConcurrencyToken()
    private const string ReservationEntity = "Reservation";
    private const string VersionProperty = "Version";
    private const string VersionPropertyType = "integer";

    // Legacy: Invoice.LineItems -> InvoiceLineItem (WithRequired, FK InvoiceId)
    private const string InvoiceEntity = "Invoice";
    private const string LineItemsNavigation = "LineItems";
    private const string InvoiceLineItemEntity = "InvoiceLineItem";

    // Legacy: Invoice.Payments -> Payment (WithRequired, FK InvoiceId)
    private const string PaymentsNavigation = "Payments";
    private const string PaymentEntity = "Payment";

    private const string InvoiceForeignKey = "InvoiceId";

    /// <inheritdoc />
    public DatabaseModelMappingDto GetModelMapping()
    {
        // Mirrors the legacy OnModelCreating order: conventions, table names,
        // concurrency tokens, then the two required one-to-many relationships.
        IReadOnlyList<string> removedConventions = [RemovedConvention];

        IReadOnlyList<DatabaseModelMappingDto.TableNameMappingDto> tableNames =
        [
            new DatabaseModelMappingDto.TableNameMappingDto(UserEntity, UserTableName)
        ];

        IReadOnlyList<DatabaseModelMappingDto.ConcurrencyTokenMappingDto> concurrencyTokens =
        [
            new DatabaseModelMappingDto.ConcurrencyTokenMappingDto(ReservationEntity, VersionProperty, VersionPropertyType)
        ];

        IReadOnlyList<DatabaseModelMappingDto.RelationshipMappingDto> relationships =
        [
            new DatabaseModelMappingDto.RelationshipMappingDto(
                InvoiceEntity,
                LineItemsNavigation,
                InvoiceLineItemEntity,
                InvoiceForeignKey,
                Required: true),
            new DatabaseModelMappingDto.RelationshipMappingDto(
                InvoiceEntity,
                PaymentsNavigation,
                PaymentEntity,
                InvoiceForeignKey,
                Required: true)
        ];

        return new DatabaseModelMappingDto(removedConventions, tableNames, concurrencyTokens, relationships);
    }

    // NEW METHODS GO HERE
}
