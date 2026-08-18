JOB_HIRE_STATUS_QUERY = """
query JobHireStatus($id: ID!) {
  marketplaceJobPosting(id: $id) {
    id
    activityStat {
      jobActivity {
        totalHired
        invitesSent
        totalUnansweredInvites
        totalInvitedToInterview
      }
    }
  }
}
"""

JOB_SEARCH_QUERY = """
query SearchJobs($filter: MarketplaceJobPostingsSearchFilter) {
  marketplaceJobPostingsSearch(
    marketPlaceJobFilter: $filter
    searchType: USER_JOBS_SEARCH
    sortAttributes: [{ field: RECENCY }]
  ) {
    totalCount
    edges {
      node {
        id
        title
        description
        ciphertext
        duration
        durationLabel
        engagement
        experienceLevel
        category
        subcategory
        enterprise
        premium
        totalApplicants
        preferredFreelancerLocation
        preferredFreelancerLocationMandatory
        createdDateTime
        publishedDateTime
        amount {
          rawValue
          currency
          displayValue
        }
        hourlyBudgetMin {
          rawValue
          currency
          displayValue
        }
        hourlyBudgetMax {
          rawValue
          currency
          displayValue
        }
        weeklyBudget {
          rawValue
          currency
          displayValue
        }
        hourlyBudgetType
        skills {
          name
          prettyName
        }
        client {
          totalHires
          totalPostedJobs
          totalReviews
          totalFeedback
          verificationStatus
          memberSinceDateTime
          totalSpent {
            rawValue
            currency
            displayValue
          }
          location {
            country
            city
            timezone
          }
        }
        job {
          attachments {
            id
            fileName
            fileSize
          }
          activityStat {
            jobActivity {
              invitesSent
              totalInvitedToInterview
              totalHired
              totalUnansweredInvites
              totalOffered
            }
          }
        }
      }
    }
    pageInfo {
      endCursor
      hasNextPage
    }
  }
}
"""
