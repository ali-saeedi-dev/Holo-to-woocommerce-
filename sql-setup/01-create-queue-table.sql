-- DB:
USE Holoo1;
GO

IF OBJECT_ID('dbo.InventoryChangeQueue','U') IS NULL
BEGIN
    CREATE TABLE dbo.InventoryChangeQueue (
        QueueID     BIGINT IDENTITY(1,1) PRIMARY KEY,
        A_Name      NVARCHAR(255) NOT NULL,
        Exist_Old   INT           NOT NULL,
        Exist_New   INT           NOT NULL,
        Diff        INT           NOT NULL,
        ChangedAt   DATETIME2(3)  NOT NULL DEFAULT SYSUTCDATETIME(),
        Sent        BIT           NOT NULL DEFAULT (0),
        LastError   NVARCHAR(4000) NULL,
        AttemptCount INT          NOT NULL CONSTRAINT DF_InvQ_AttemptCount DEFAULT(0),
        NextTryAt    DATETIME2(3) NOT NULL CONSTRAINT DF_InvQ_NextTryAt DEFAULT(SYSUTCDATETIME()),
        SentAt       DATETIME2(3) NULL
    );
END
ELSE
BEGIN
    IF COL_LENGTH('dbo.InventoryChangeQueue','AttemptCount') IS NULL
        ALTER TABLE dbo.InventoryChangeQueue
        ADD AttemptCount INT NOT NULL CONSTRAINT DF_InvQ_AttemptCount DEFAULT(0) WITH VALUES;

    IF COL_LENGTH('dbo.InventoryChangeQueue','NextTryAt') IS NULL
        ALTER TABLE dbo.InventoryChangeQueue
        ADD NextTryAt DATETIME2(3) NOT NULL CONSTRAINT DF_InvQ_NextTryAt DEFAULT (SYSUTCDATETIME()) WITH VALUES;

    IF COL_LENGTH('dbo.InventoryChangeQueue','SentAt') IS NULL
        ALTER TABLE dbo.InventoryChangeQueue
        ADD SentAt DATETIME2(3) NULL;
END
GO

-- ایندکس‌ها
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_InvQ_Sent_QueueID' AND object_id=OBJECT_ID('dbo.InventoryChangeQueue'))
    CREATE INDEX IX_InvQ_Sent_QueueID ON dbo.InventoryChangeQueue (Sent, QueueID);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_InvQ_Pending' AND object_id=OBJECT_ID('dbo.InventoryChangeQueue'))
    CREATE INDEX IX_InvQ_Pending ON dbo.InventoryChangeQueue (Sent, NextTryAt, QueueID);
GO
